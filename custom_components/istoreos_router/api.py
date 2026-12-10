"""iStoreOS ubus JSON-RPC 客户端。

融合三方长处：
- ha-openwrt：ubus session/login + call 的 JSON-RPC 通道、系统/网络/服务采集
- fujr：批量思路（本实现用一次 dump 多对象读取）、ethers 命名来源
- iStoreOS_Flow：硬盘多挂载点、网口 sysfs 速率、代理进程检测（改走 file.exec）

所有 file.exec 命令必须用 ACL 授权的完整路径（如 /bin/df），
command=可执行文件路径，params=参数数组，不能带管道符。
"""
from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from .const import (
    DEFAULT_UBUS_PATH,
    LOGGER,
    PROXY_PROCESS_KEYS,
    SERVICE_WHITELIST,
)


class IStoreOSError(Exception):
    """集成异常基类。"""


class IStoreOSAuthError(IStoreOSError):
    """认证失败。"""


class IStoreOSConnectionError(IStoreOSError):
    """连接失败。"""


class IStoreOSApi:
    """iStoreOS ubus JSON-RPC 客户端。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str,
        password: str,
        port: int = 80,
        use_ssl: bool = False,
        verify_ssl: bool = True,
        ubus_path: str = DEFAULT_UBUS_PATH,
    ) -> None:
        self.session = session
        self.host = host
        self.username = username
        self.password = password
        scheme = "https" if use_ssl else "http"
        self.use_ssl = use_ssl
        self.verify_ssl = verify_ssl
        path = ubus_path if ubus_path.startswith("/") else f"/{ubus_path}"
        self.base_url = f"{scheme}://{host}:{port}{path}"
        self._session_id = ""
        self._semaphore = asyncio.Semaphore(4)
        self.hostname = "iStoreOS"
        self.model = "iStoreOS Router"

    # ------------------------------------------------------------------ 核心 RPC
    async def _rpc(self, method: str, params: list[Any], req_id: int = 1) -> Any:
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
        try:
            async with self._semaphore:
                async with self.session.post(
                    self.base_url,
                    json=payload,
                    ssl=self.verify_ssl if self.use_ssl else False,
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    resp.raise_for_status()
                    data = await resp.json(content_type=None)
        except asyncio.TimeoutError as err:
            raise IStoreOSConnectionError(f"连接 {self.host} 超时") from err
        except aiohttp.ClientConnectorError as err:
            raise IStoreOSConnectionError(f"无法连接 {self.host}:{self.base_url}") from err
        except aiohttp.ClientResponseError as err:
            if err.status == 404:
                raise IStoreOSConnectionError(
                    "ubus 端点不存在，请确认已装 uhttpd-mod-ubus / rpcd"
                ) from err
            raise IStoreOSConnectionError(f"HTTP {err.status}: {err}") from err
        except aiohttp.ClientError as err:
            raise IStoreOSConnectionError(f"请求失败: {err}") from err

        if isinstance(data, dict) and data.get("error"):
            raise IStoreOSApiError(str(data["error"]))
        return data.get("result")

    async def login(self) -> bool:
        """session/login 换取 ubus_rpc_session。"""
        result = await self._rpc(
            "call",
            [
                "00000000000000000000000000000000",
                "session",
                "login",
                {"username": self.username, "password": self.password},
            ],
        )
        if not isinstance(result, list) or not result or result[0] != 0:
            raise IStoreOSAuthError(f"登录失败，请检查用户名密码: {result}")
        info = result[1] if len(result) > 1 else {}
        self._session_id = info.get("ubus_rpc_session", "")
        if not self._session_id:
            raise IStoreOSAuthError("登录响应里没有 session id")
        LOGGER.debug("ubus 登录成功 session=%s", self._session_id[:8])
        return True

    async def call(self, obj: str, method: str, params: dict[str, Any] | None = None) -> Any:
        """调用 ubus 对象方法，session 过期自动重登一次。"""
        result = await self._rpc(
            "call", [self._session_id, obj, method, params or {}], req_id=2
        )
        # code 6/ -32002 视为 session 失效
        if isinstance(result, list) and result and result[0] in (6,) or (
            isinstance(result, dict) and result.get("code") == -32002
        ):
            LOGGER.debug("ubus session 可能过期，重新登录")
            await self.login()
            result = await self._rpc(
                "call", [self._session_id, obj, method, params or {}], req_id=2
            )
        if not isinstance(result, list) or len(result) < 1:
            return None
        if result[0] != 0:
            raise IStoreOSApiError(f"{obj}.{method} 返回错误码 {result[0]}")
        return result[1] if len(result) > 1 else None

    async def exec(self, command: str, *args: str) -> str:
        """走 file.exec 执行白名单命令，返回 stdout。"""
        params = {"command": command, "params": [str(a) for a in args]}
        result = await self.call("file", "exec", params)
        if isinstance(result, dict):
            return result.get("stdout", "")
        return ""

    async def test_connection(self) -> dict[str, Any]:
        """配置流程用：登录 + 取系统信息。"""
        await self.login()
        info = await self.call("system", "info")
        board = {}
        try:
            board = await self.call("system", "board") or {}
        except IStoreOSApiError:
            pass
        return {"info": info or {}, "board": board}

    # ------------------------------------------------------------------ 采集方法
    async def get_system_info(self) -> dict[str, Any]:
        info = await self.call("system", "info") or {}
        return info

    async def get_board(self) -> dict[str, Any]:
        try:
            return await self.call("system", "board") or {}
        except IStoreOSApiError:
            return {}

    async def get_interfaces(self) -> list[dict[str, Any]]:
        data = await self.call("network.interface", "dump") or {}
        return data.get("interface", [])

    async def get_network_devices(self) -> dict[str, Any]:
        """各网口状态（含速率/双工/收发字节）。"""
        out: dict[str, Any] = {}
        names = await self._list_net_devices()
        for name in names:
            try:
                st = await self.call("network.device", "status", {"name": name})
                if st:
                    out[name] = st
            except IStoreOSApiError:
                continue
        return out

    async def _list_net_devices(self) -> list[str]:
        """从 /sys/class/net 读网口列表（file.list + 读 operstate）。"""
        result = await self.call("file", "list", {"path": "/sys/class/net"}) or {}
        entries = result if isinstance(result, list) else result.get("entries", [])
        names = []
        for e in entries:
            name = e.get("name") if isinstance(e, dict) else str(e)
            if name and not name.startswith("."):
                names.append(name)
        return names

    async def get_net_speed(self, iface: str) -> int:
        """sysfs 读取网口协商速率（M），-1 表示未连接。"""
        try:
            out = await self.exec("/bin/cat", f"/sys/class/net/{iface}/speed")
            val = int(out.strip())
            return val if val > 0 else 0
        except (ValueError, IStoreOSApiError):
            return 0

    async def get_disks(self) -> list[dict[str, Any]]:
        """df -k 解析各挂载点占用。"""
        out = await self.exec("/bin/df", "-k")
        disks: list[dict[str, Any]] = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 6:
                continue
            fs, blocks, used, avail, pct, mount = (
                parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
            )
            # 过滤噪音：虚拟文件系统 + docker 深层 hash 路径（名字长得没法看）
            if fs in ("tmpfs", "devtmpfs"):
                continue
            if mount in ("/rom", "/dev", "/proc", "/sys"):
                continue
            if "/overlay2/" in mount or len(mount) > 40:
                continue
            try:
                total_m = round(int(blocks) / 1024, 1)
                used_m = round(int(used) / 1024, 1)
                free_m = round(int(avail) / 1024, 1)
                percent = float(pct.rstrip("%")) if pct.endswith("%") else 0.0
            except ValueError:
                continue
            disks.append(
                {
                    "filesystem": fs,
                    "mount": mount,
                    "total": total_m,
                    "used": used_m,
                    "free": free_m,
                    "percent": percent,
                }
            )
        return disks

    async def get_services(self) -> dict[str, dict[str, Any]]:
        """service list + rc list 汇总服务运行状态。"""
        result: dict[str, dict[str, Any]] = {}
        try:
            rc = await self.call("rc", "list") or {}
        except IStoreOSApiError:
            rc = {}
        for name, meta in rc.items():
            result[name] = {
                "enabled": bool(meta.get("enabled", False)),
                "running": bool(meta.get("running", False)),
            }
        try:
            svc = await self.call("service", "list") or {}
        except IStoreOSApiError:
            svc = {}
        for name, meta in svc.items():
            instances = meta.get("instances", {}) or {}
            running = any(bool(i.get("running")) for i in instances.values())
            entry = result.setdefault(name, {"enabled": True, "running": False})
            entry["running"] = running
        # 只保留白名单，避免几百个服务
        return {
            name: meta
            for name, meta in result.items()
            if name.lower() in SERVICE_WHITELIST
        }

    async def manage_service(self, name: str, action: str) -> bool:
        """启停服务：走 ubus rc.init（action=start/stop/restart）。"""
        await self.call("rc", "init", {"name": name, "action": action})
        return True

    async def get_wireless(self) -> dict[str, Any]:
        try:
            return await self.call("network.wireless", "status") or {}
        except IStoreOSApiError:
            return {}

    async def get_arp_clients(self, lan_devices: set[str] | None = None) -> list[dict[str, Any]]:
        """解析 /proc/net/arp 得到 LAN 在线客户端（IP + MAC + 接口）。

        旁路由自己不发 DHCP，dhcp.leases 是空的；ARP 表是唯一可靠的
        接入设备来源。flags=0x2 表示条目完整（真实可达），0x0 为失败条目。
        """
        try:
            out = await self.exec("/bin/cat", "/proc/net/arp")
        except IStoreOSApiError:
            return []
        clients: list[dict[str, Any]] = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 6:
                continue
            ip, _hwtype, flags, mac, _mask, dev = parts[:6]
            if flags != "0x2" or mac in ("00:00:00:00:00:00", ""):
                continue
            # 只保留 LAN 侧客户端：默认白名单优先，否则排除 docker 网桥与 WAN
            if lan_devices:
                if dev not in lan_devices:
                    continue
            else:
                if dev.startswith("br-") and dev != "br-lan":
                    continue
                if not ip.startswith(("192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2")):
                    continue
            clients.append({"ip": ip, "mac": mac.lower(), "interface": dev})
        return clients

    async def get_dhcp_leases(self) -> list[dict[str, Any]]:
        """读 dnsmasq lease 文件（file.read）。"""
        try:
            raw = await self.call("file", "read", {"path": "/tmp/dhcp.leases"}) or {}
        except IStoreOSApiError:
            return []
        data = raw.get("data", "") if isinstance(raw, dict) else ""
        if isinstance(data, str):
            content = data
        else:
            # base64
            import base64
            try:
                content = base64.b64decode(data).decode(errors="ignore")
            except Exception:
                return []
        leases = []
        for line in content.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                leases.append({"mac": parts[1], "ip": parts[2], "hostname": parts[3]})
        return leases

    async def get_conntrack(self) -> dict[str, int]:
        try:
            cur = await self.exec("/bin/cat", "/proc/sys/net/netfilter/nf_conntrack_count")
            mx = await self.exec("/bin/cat", "/proc/sys/net/netfilter/nf_conntrack_max")
            return {"current": int(cur.strip()), "max": int(mx.strip())}
        except (ValueError, IStoreOSApiError):
            return {"current": 0, "max": 0}

    async def get_proxy_status(self) -> dict[str, bool]:
        """通过服务运行状态判断代理插件是否在跑（比进程 grep 更可靠）。"""
        services = await self.get_services()
        result = {}
        for name, meta in services.items():
            low = name.lower()
            if any(k in low for k in PROXY_PROCESS_KEYS):
                result[name] = meta.get("running", False)
        return result

    async def get_wan_latency(self) -> float | None:
        """ping 公共 DNS 测外网延迟（iStoreOS_Flow 思路，ACL 授权 /usr/bin/ping）。"""
        try:
            out = await self.exec("/bin/ping", "-c", "1", "-W", "1", "223.5.5.5")
            for token in out.split():
                if token.startswith("time="):
                    return float(token[5:].replace("ms", ""))
        except (ValueError, IStoreOSApiError):
            pass
        return None

    async def set_wifi(self, enabled: bool) -> bool:
        """主路由模式：UCI 开关无线（无线使能）。"""
        # 逐个 wireless 设备设置 disabled
        value = "0" if enabled else "1"
        await self.call("uci", "set", {"config": "wireless", "type": "device", "value": f"disabled={value}"})
        await self.call("uci", "commit", {"config": "wireless"})
        await self.exec("/sbin/wifi", "reload")
        return True


class IStoreOSApiError(IStoreOSError):
    """ubus 调用返回错误。"""
