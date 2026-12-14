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
    is_real_service,
)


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

    async def get_net_speed(self, iface: str) -> int:
        """sysfs 读取网口协商速率（M），-1 表示未连接。"""
        try:
            out = await self.exec("/bin/cat", f"/sys/class/net/{iface}/speed")
            val = int(out.strip())
            return val if val > 0 else 0
        except (ValueError, IStoreOSApiError):
            return 0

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
        """service list + rc list 汇总服务运行状态。

        rc list 会把 /etc/init.d 下的备份文件（.apk-new / .bak-*）也列出来，
        用 is_real_service 过滤；返回全部合法服务，具体出哪些实体由
        配置界面勾选（CONF_ENABLED_SERVICES）决定。
        """
        result: dict[str, dict[str, Any]] = {}
        try:
            rc = await self.call("rc", "list") or {}
        except IStoreOSApiError:
            rc = {}
        for name, meta in rc.items():
            if not is_real_service(name):
                continue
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
