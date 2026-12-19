"""iStoreOS ubus JSON-RPC 客户端。

采集实现要点：
- ubus session/login + call 的 JSON-RPC 通道、系统/网络/服务采集
- 一次 dump 多对象读取；ethers 作为命名来源
- 硬盘多挂载点、网口 sysfs 速率、代理进程检测（改走 file.exec）

所有 file.exec 命令必须用 ACL 授权的完整路径（如 /bin/df），
command=可执行文件路径，params=参数数组，不能带管道符。
"""
from __future__ import annotations

import asyncio
import ipaddress
import time
from typing import Any

import aiohttp

from .const import (
    DEFAULT_LATENCY_TARGET,
    DEFAULT_UBUS_PATH,
    LOGGER,
    is_real_service,
)

# rpcd 对无效会话（rpcd 重启、超时）返回的状态码：UBUS_STATUS_PERMISSION_DENIED
UBUS_PERMISSION_DENIED = 4
# 重登的冷却秒数：真是 ACL 没放行时，避免每个被拒的调用都去登录一次
RELOGIN_COOLDOWN = 60.0


def _is_private_ip(ip: str) -> bool:
    """RFC1918 / 环回 / 链路本地判断。"""
    parts = ip.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return False
    a, b = int(parts[0]), int(parts[1])
    return (
        a == 10
        or a == 127
        or (a == 172 and 16 <= b <= 31)
        or (a == 192 and b == 168)
        or (a == 169 and b == 254)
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
        self.port = port
        self._session_id = ""
        self._last_relogin = 0.0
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
        # 刚登录成功：短时间内再遇到「权限拒绝」就是 ACL 真的没放行，不必重登
        self._last_relogin = time.monotonic()
        LOGGER.debug("ubus 登录成功 session=%s", self._session_id[:8])
        return True

    async def call(self, obj: str, method: str, params: dict[str, Any] | None = None) -> Any:
        """调用 ubus 对象方法，session 过期自动重登一次。"""
        result = await self._rpc(
            "call", [self._session_id, obj, method, params or {}], req_id=2
        )
        # rpcd 对失效的会话（rpcd 重启、超时）返回 PERMISSION_DENIED。重登后仍是 4
        # 就是 ACL 真的没放行，照常抛错；冷却时间内不重复登录
        if (
            isinstance(result, list)
            and result
            and result[0] == UBUS_PERMISSION_DENIED
            and time.monotonic() - self._last_relogin > RELOGIN_COOLDOWN
        ):
            LOGGER.debug("ubus 调用被拒，可能会话已失效，重新登录后重试: %s.%s", obj, method)
            self._last_relogin = time.monotonic()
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
        """走 file.exec 执行白名单命令，返回 stdout。

        命令失败（退出码非 0 且没有任何输出）时抛 IStoreOSApiError，
        不把失败当成「空数据」。
        """
        params = {"command": command, "params": [str(a) for a in args]}
        result = await self.call("file", "exec", params)
        if not isinstance(result, dict):
            return ""
        stdout = result.get("stdout") or ""
        code = result.get("code")
        if code not in (None, 0) and not stdout.strip():
            stderr = (result.get("stderr") or "").strip()
            raise IStoreOSApiError(f"{command} 退出码 {code}" + (f": {stderr}" if stderr else ""))
        return stdout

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

    async def get_router_mac(self) -> str:
        """读取路由器的稳定 MAC（LAN 网桥），用作跨 IP 不变的唯一标识。

        系统信息里没有序列号，hostname 固定为 iStoreOS，board_name 也随硬件
        变化，因此以网口 MAC 作为稳定标识最可靠。依次尝试常见的 LAN 网桥
        名，读不到就返回空串（调用方回退到 host，不比现状更差）。
        """
        for dev in ("br-lan", "lan", "eth0", "eth1"):
            try:
                mac = await self.exec("/bin/cat", f"/sys/class/net/{dev}/address")
            except (IStoreOSApiError, IStoreOSError):
                continue
            mac = (mac or "").strip().lower()
            if mac and len(mac) >= 11:
                return mac
        return ""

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

    async def get_disks(self) -> list[dict[str, Any]]:
        """df -k 解析各挂载点占用（同一挂载点重复出现时只保留第一条）。"""
        out = await self.exec("/bin/df", "-k")
        disks: list[dict[str, Any]] = []
        seen_mounts: set[str] = set()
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
            # iStoreOS 偶发同一挂载点出现两次（如 /boot），必须去重防 unique_id 撞车
            if mount in seen_mounts:
                continue
            try:
                total_m = round(int(blocks) / 1024, 1)
                used_m = round(int(used) / 1024, 1)
                free_m = round(int(avail) / 1024, 1)
                percent = float(pct.rstrip("%")) if pct.endswith("%") else 0.0
            except ValueError:
                continue
            seen_mounts.add(mount)
            entry = {
                "filesystem": fs,
                "mount": mount,
                "total": total_m,
                "used": used_m,
                "free": free_m,
                "percent": percent,
            }
            # 同一块盘常以多个挂载点出现（/ 与 /overlay、docker 数据目录的 bind mount）：
            # 文件系统相同，或 容量/已用/可用 三项完全一致，视为重复，只留路径最短的
            dup = next(
                (
                    i
                    for i, d in enumerate(disks)
                    if d["filesystem"] == fs
                    or (d["total"], d["used"], d["free"]) == (total_m, used_m, free_m)
                ),
                None,
            )
            if dup is None:
                disks.append(entry)
            elif len(mount) < len(disks[dup]["mount"]):
                disks[dup] = entry
        return disks

    async def get_services(self) -> dict[str, dict[str, Any]]:
        """rc list + service list 汇总服务运行状态。

        rc list 给出「开机自启 / 正在运行」，service list 补充 procd 实例的运行状态
        （instances.<实例>.running）。rc list 会把 /etc/init.d 下的备份文件
        （.apk-new / .bak-*）也列出来，用 is_real_service 过滤；返回全部合法服务，
        具体出哪些实体由配置界面勾选（CONF_ENABLED_SERVICES）决定。

        任一步失败都直接抛错，由上层把整组标成采集失败（实体显示不可用）：
        把「读不到」当成「没在运行」会让所有开关一起显示成关。
        """
        rc = await self.call("rc", "list") or {}
        result: dict[str, dict[str, Any]] = {}
        for name, meta in rc.items():
            if not is_real_service(name):
                continue
            result[name] = {
                "enabled": bool(meta.get("enabled", False)),
                "running": bool(meta.get("running", False)),
            }
        svc = await self.call("service", "list") or {}
        for name, meta in svc.items():
            instances = meta.get("instances", {}) or {}
            running = any(bool(i.get("running")) for i in instances.values())
            entry = result.setdefault(name, {"enabled": True, "running": False})
            entry["running"] = running
        # 返回全部合法服务
        return result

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
                if not _is_private_ip(ip):
                    continue
            clients.append({"ip": ip, "mac": mac.lower(), "interface": dev})
        return clients

    async def get_conntrack(self) -> dict[str, int]:
        try:
            cur = await self.exec("/bin/cat", "/proc/sys/net/netfilter/nf_conntrack_count")
            mx = await self.exec("/bin/cat", "/proc/sys/net/netfilter/nf_conntrack_max")
            return {"current": int(cur.strip()), "max": int(mx.strip())}
        except (ValueError, IStoreOSApiError):
            return {"current": 0, "max": 0}

    # awk 预处理：只输出「私网 src -> 外网 dst」的去重源 IP。
    # 不能直接 cat /proc/net/nf_conntrack（file.exec 报 Operation not
    # supported，file.read 只有 4KB 会被截断），在路由器上先过滤，
    # 输出只有几十字节，彻底绕开两个限制。
    _AWK_CONNTRACK_CLIENTS = (
        '{ src=""; dst=""'
        '; for(i=1;i<=NF;i++){'
        ' if(src=="" && $i ~ /^src=/) src=substr($i,5)'
        '; else if(src!="" && $i ~ /^dst=/){ dst=substr($i,5); break }'
        " }"
        '; if(src=="") next'
        '; split(src,a,".")'
        '; if(a[1]=="192"&&a[2]=="168") priv=1'
        '; else if(a[1]=="10") priv=1'
        '; else if(a[1]=="172"&&a[2]>=16&&a[2]<=31) priv=1'
        "; else next"
        '; if(src ~ /\\.255$/) next'
        '; split(dst,b,".")'
        # 广播/组播目的地址是设备发现协议（摄像头/打印机探测），
        # 不是真正的转发流量，必须排除——否则 .123/.130 这类
        # 不走旁路由的设备会被误判进来
        '; if(dst ~ /\\.255$/) next'
        '; if(b[1]=="192"&&b[2]=="168") next'
        '; else if(b[1]=="10") next'
        '; else if(b[1]=="172"&&b[2]>=16&&b[2]<=31) next'
        '; else if(b[1]=="127") next'
        '; else if(b[1]>=224&&b[1]<=239) next'
        '; if(!seen[src]++) print src'
        " }"
    )

    async def get_conntrack_clients(self) -> set[str]:
        """找出「真正经本机转发」的客户端 IP。

        判据：conntrack 原始方向 src 是私网地址、dst 是非私网地址
        （流量确实被路由转发出去了）。只连本机服务（DNS/AGH 等）的
        设备 dst=本机，不算走旁路由。路由器自身接口 IP 由协调器剔除。
        """
        try:
            out = await self.exec(
                "/usr/bin/awk", self._AWK_CONNTRACK_CLIENTS, "/proc/net/nf_conntrack"
            )
            routed = {l.strip() for l in out.splitlines() if l.strip()}
            if routed:
                return routed
            # awk 输出为空可能是确实没有转发流量，也可能是命令失败
        except IStoreOSApiError as err:
            LOGGER.debug("awk 读 conntrack 失败，退回 file.read: %s", err)
        # 兜底：file.read（rpcd 限 4KB，只有部分数据）
        raw = await self.read_file("/proc/net/nf_conntrack")
        routed: set[str] = set()
        for line in raw.splitlines():
            if not line.startswith("ipv4"):
                continue
            src_pos = line.find("src=")
            dst_pos = line.find("dst=")
            if src_pos < 0 or dst_pos < 0:
                continue
            src = line[src_pos + 4:].split()[0]
            dst = line[dst_pos + 4:].split()[0]
            if not _is_private_ip(src) or _is_private_ip(dst):
                continue
            dst_parts = dst.split(".")
            dst_a = int(dst_parts[0]) if dst_parts[0].isdigit() else 0
            if dst_a >= 224 or dst.endswith(".255") or src.endswith(".255"):
                continue
            if src.startswith("127.") or src == self.host:
                continue
            routed.add(src)
        return routed

    async def read_file(self, path: str) -> str:
        """file.read 读文件（文本或 base64 都能解），失败返回空串。"""
        try:
            result = await self.call("file", "read", {"path": path}) or {}
        except IStoreOSApiError as err:
            LOGGER.debug("file.read %s 失败: %s", path, err)
            return ""
        data = result.get("data") if isinstance(result, dict) else None
        if data is None:
            return ""
        if isinstance(data, bytes):
            return data.decode(errors="ignore")
        if isinstance(data, str):
            # rpcd 返回 base64 时带 encoding 字段
            if result.get("encoding") == "base64":
                import base64

                try:
                    return base64.b64decode(data).decode(errors="ignore")
                except Exception:  # noqa: BLE001
                    return ""
            return data
        return ""

    async def get_cpu_times(self) -> tuple[int, int] | None:
        """读 /proc/stat 第一行 cpu 时间（busy/total），用于两次轮询算 CPU 使用率。"""
        try:
            out = await self.exec("/bin/cat", "/proc/stat")
        except IStoreOSApiError:
            return None
        for line in out.splitlines():
            if line.startswith("cpu "):
                parts = [int(x) for x in line.split()[1:] if x.isdigit()]
                if len(parts) >= 5:
                    total = sum(parts)
                    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                    return (total, idle)
                return None
        return None

    async def get_cpu_temperature(self) -> float | None:
        """读 CPU 温度（℃）：thermal_zone 优先，hwmon 兜底。

        虚拟机 / 无温度硬件的机器上 thermal 与 hwmon 都为空，返回 None，
        由上层据此不创建温度实体。
        """
        try:
            zones = await self._read_temperature_zones("/sys/class/thermal", "thermal_zone")
            if zones is None:
                zones = await self._read_temperature_zones("/sys/class/hwmon", "hwmon")
            if not zones:
                return None
            # 多个温度源取最大值（通常即 CPU）
            return round(max(zones) / 1000.0, 1)
        except (IStoreOSApiError, ValueError):
            return None

    async def _read_temperature_zones(self, base: str, prefix: str) -> list[int] | None:
        """列出 base 目录下 prefix*/temp(_input) 并读取毫摄氏度值。

        目录不存在返回 None（与「存在但为空」区分，None 时尝试下一个来源）。
        """
        try:
            listing = await self.call("file", "list", {"path": base}) or {}
        except IStoreOSApiError:
            return None
        entries = [e.get("name") for e in listing.get("entries", []) or [] if e.get("name")]
        zones = [n for n in entries if n.startswith(prefix)]
        if not zones:
            return []
        temps: list[int] = []
        for zone in zones:
            for leaf in ("temp", "temp1_input"):
                try:
                    raw = await self.call(
                        "file", "read", {"path": f"{base}/{zone}/{leaf}"}
                    )
                except IStoreOSApiError:
                    continue
                data = (raw or {}).get("data", "") if isinstance(raw, dict) else ""
                text = str(data).strip()
                if text.isdigit():
                    temps.append(int(text))
                    break
        return temps

    async def get_wifi_assoc(self) -> dict[str, dict[str, Any]]:
        """iwinfo assoclist：每个无线客户端的信号/速率/接入时长。

        返回 {mac: {rssi, rx_rate, tx_rate, band, connected_time}}。
        无无线硬件或无 iwinfo 包返回空 dict（上层据此不建实体/属性）。
        """
        try:
            listing = await self.call("iwinfo", "devices") or {}
        except IStoreOSApiError:
            return {}
        devices = [
            d.get("name") for d in listing.get("devices", []) or [] if d.get("name")
        ]
        assoc: dict[str, dict[str, Any]] = {}
        for dev in devices:
            try:
                res = await self.call("iwinfo", "assoclist", {"device": dev}) or {}
            except IStoreOSApiError:
                continue
            for c in res.get("results", []) or []:
                mac = str(c.get("mac", "")).strip().lower()
                if not mac:
                    continue
                rx = c.get("rx", {}) or {}
                tx = c.get("tx", {}) or {}
                # iwinfo 的 rate 单位是 kbit/s，换算成 Mbit/s
                rx_mbps = round(rx.get("rate", 0) / 1000.0, 1) if rx.get("rate") else None
                tx_mbps = round(tx.get("rate", 0) / 1000.0, 1) if tx.get("rate") else None
                assoc[mac] = {
                    "rssi": c.get("signal"),
                    "rx_rate": rx_mbps,
                    "tx_rate": tx_mbps,
                    "band": c.get("band"),
                    "connected_time": c.get("connected_time"),
                }
        return assoc

    async def get_wifi_radios(self) -> dict[str, dict[str, Any]]:
        """iwinfo info：每个无线接口的运行状态（信道/SSID/功率/加密等）。

        返回 {device: {...}}；无无线硬件返回空 dict。
        """
        try:
            listing = await self.call("iwinfo", "devices") or {}
        except IStoreOSApiError:
            return {}
        devices = [
            d.get("name") for d in listing.get("devices", []) or [] if d.get("name")
        ]
        radios: dict[str, dict[str, Any]] = {}
        for dev in devices:
            try:
                info = await self.call("iwinfo", "info", {"device": dev}) or {}
            except IStoreOSApiError:
                continue
            enc = info.get("encryption", {}) or {}
            radios[dev] = {
                "ssid": info.get("ssid"),
                "channel": info.get("channel"),
                "frequency": info.get("frequency"),
                "tx_power": info.get("tx_power"),
                "signal": info.get("signal"),
                "bitrate": round(info.get("bitrate", 0) / 1000.0, 1)
                if info.get("bitrate")
                else None,
                "encryption": enc.get("alg") if enc.get("enabled") else "None",
                "hw_modes": info.get("hwmodes_text"),
            }
        return radios


    async def get_wan_latency(self, target: str = DEFAULT_LATENCY_TARGET) -> float | None:
        """ping 指定目标测外网延迟（目标可在选项里改，只接受 IPv4 字面量）。"""
        try:
            ipaddress.IPv4Address(target)
        except ipaddress.AddressValueError:
            LOGGER.debug("延迟探测目标不是 IPv4 地址，跳过: %s", target)
            return None
        try:
            out = await self.exec("/bin/ping", "-c", "1", "-W", "1", target)
            for token in out.split():
                if token.startswith("time="):
                    return float(token[5:].replace("ms", ""))
        except (ValueError, IStoreOSApiError):
            pass
        return None

    async def _wifi_radios(self) -> list[str]:
        """wireless 配置里的 radio 段名（类型 wifi-device）。"""
        res = await self.call("uci", "get", {"config": "wireless"}) or {}
        return [
            name
            for name, sec in (res.get("values") or {}).items()
            if isinstance(sec, dict) and sec.get(".type") == "wifi-device"
        ]

    async def set_wifi(self, enabled: bool) -> None:
        """主路由模式：开关无线（改各 radio 的 disabled，提交后 reload）。

        新旧 rpcd 的 uci.set 参数不同（新版 values 对象 / 旧版 option+value），
        先按新版调用，被拒再退回旧版。需要 rpcd ACL 授予 uci 的 wireless 写权限，
        以及 file.exec /sbin/wifi。
        """
        value = "0" if enabled else "1"
        radios = await self._wifi_radios()
        if not radios:
            raise IStoreOSApiError("路由器的 wireless 配置里没有 radio，无法开关无线")
        errors: list[str] = []
        for style in ("values", "option"):
            try:
                for radio in radios:
                    if style == "values":
                        params = {"config": "wireless", "section": radio, "values": {"disabled": value}}
                    else:
                        params = {"config": "wireless", "section": radio, "option": "disabled", "value": value}
                    await self.call("uci", "set", params)
                break
            except IStoreOSApiError as err:
                errors.append(f"{style}: {err}")
                # 撤销本轮回写了一半的改动
                await self.call("uci", "revert", {"config": "wireless"})
        else:
            raise IStoreOSApiError(
                "uci.set 被拒绝（" + "；".join(errors) + "）。"
                "请确认路由器 rpcd ACL 授予了 uci 的 wireless 写权限"
            )
        try:
            await self.call("uci", "commit", {"config": "wireless"})
        except IStoreOSApiError as err:
            await self.call("uci", "revert", {"config": "wireless"})
            raise IStoreOSApiError(f"uci.commit 失败: {err}") from err
        await self.exec("/sbin/wifi", "reload")


class IStoreOSApiError(IStoreOSError):
    """ubus 调用返回错误。"""
