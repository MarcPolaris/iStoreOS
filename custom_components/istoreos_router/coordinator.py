"""iStoreOS Router 数据协调器：一次采集，按运行模式清洗数据。

数据源：ubus JSON-RPC + file.exec（系统 / 网口 / 磁盘 / 服务 / ARP / conntrack）。
主/旁路由按 options.router_mode 产出不同数据子集。

接入设备精准判断：只把 conntrack 里「确实经本机转发到外网」的设备算作
走旁路由的终端（网关=.2）；只连本机服务（DNS/AGH）的不算。
"""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import IStoreOSApi, IStoreOSAuthError, IStoreOSError
from .const import (
    CONF_CLIENTS_SCAN_INTERVAL,
    CONF_ENABLED_GROUPS,
    CONF_HIDE_UNAVAILABLE,
    CONF_LAN_DEVICES,
    CONF_NAME_PRIORITY,
    CONF_OFFLINE_GRACE,
    CONF_ROUTER_MODE,
    CONF_SCAN_INTERVAL,
    CONF_SYSTEM_SCAN_INTERVAL,
    CONF_TRACK_ALL,
    CONF_TRACKERS,
    DEFAULT_CLIENTS_SCAN_INTERVAL,
    DEFAULT_HIDE_UNAVAILABLE,
    DEFAULT_NAME_PRIORITY,
    DEFAULT_OFFLINE_GRACE,
    DEFAULT_ROUTER_MODE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYSTEM_SCAN_INTERVAL,
    DEFAULT_TRACK_ALL,
    DOMAIN,
    GROUP_CLIENTS,
    GROUP_INTERFACES,
    GROUP_SERVICES,
    GROUP_STORAGE,
    GROUP_SYSTEM,
    LOGGER,
    MODE_MAIN,
    norm_service,
)


def normalize_mac(mac: str | None) -> str:
    if not mac:
        return ""
    return mac.strip().lower().replace("-", ":").replace(".", ":")


class IStoreOSCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """采集并清洗 iStoreOS 数据，按主/旁路由模式产出不同数据子集。"""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: IStoreOSApi,
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.data.get('host', 'istoreos')}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.entry = entry
        self.api = api
        self.host = entry.data.get("host", "")
        # 稳定标识：优先用网口 MAC（不随 IP 变化），取不到时回退 host。
        # 由 __init__.py 在首次刷新前写入。
        self.mac: str = entry.data.get("mac", "") or self.host
        self.mode: str = entry.options.get(CONF_ROUTER_MODE, DEFAULT_ROUTER_MODE)
        self.device_id: str | None = None
        self.hostname = "iStoreOS"
        self.model = "iStoreOS"
        self.sw_version: str | None = None
        self._last_seen: dict[str, float] = {}
        self._prev_cpu: tuple[int, int] | None = None
        self._tier_last: dict[str, float] = {}
        self._frag: dict[str, dict[str, Any]] = {}
        self._reauth_started = False
        # 协调器心跳取两档中较快的间隔；各档内部自行判断是否到点采集
        self.update_interval = timedelta(
            seconds=min(self.system_interval, self.clients_interval)
        )

    @property
    def is_main(self) -> bool:
        return self.mode == MODE_MAIN

    def _start_reauth(self) -> None:
        """密码失效时拉起重新认证流程（一次失效只拉一次，成功后复位）。"""
        if self._reauth_started:
            return
        self._reauth_started = True
        LOGGER.warning("iStoreOS ubus 登录失败，已触发重新认证流程")
        self.entry.async_start_reauth(self.hass)

    @property
    def device_name(self) -> str:
        return "系统概览"

    def _opt(self, key: str, default: Any = None) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

    @property
    def hide_unavailable(self) -> bool:
        """读不到的数据（VM 无温度源/无无线硬件）是否直接隐藏实体。"""
        return bool(self._opt(CONF_HIDE_UNAVAILABLE, DEFAULT_HIDE_UNAVAILABLE))

    def group_enabled(self, key: str) -> bool:
        """实体分组开关；未配置时视为全开（兼容旧版本 options）。"""
        groups = self._opt(CONF_ENABLED_GROUPS)
        if groups is None:
            return True
        return key in groups

    def _interval(self, key: str, default: int) -> int:
        val = self._opt(key)
        if not val:
            val = self._opt(CONF_SCAN_INTERVAL) or default
        return max(int(val), 3)

    @property
    def system_interval(self) -> int:
        """系统/接口/存储/服务档刷新间隔（秒）。"""
        return self._interval(CONF_SYSTEM_SCAN_INTERVAL, DEFAULT_SYSTEM_SCAN_INTERVAL)

    @property
    def clients_interval(self) -> int:
        """终端追踪档刷新间隔（秒）。"""
        return self._interval(CONF_CLIENTS_SCAN_INTERVAL, DEFAULT_CLIENTS_SCAN_INTERVAL)

    def _tier_due(self, tier: str, interval: int) -> bool:
        now = time.monotonic()
        last = self._tier_last.get(tier)
        if last is None or now - last >= interval:
            self._tier_last[tier] = now
            return True
        return False

    @property
    def enabled_services(self) -> list[str]:
        """配置界面勾选的服务列表（与路由器上实际存在的服务取交集，连/下划线等价）。"""
        conf = self._opt("enabled_services")
        if not conf:
            from .const import SERVICE_WHITELIST

            conf = list(SERVICE_WHITELIST)
        discovered = {norm_service(n) for n in (self.data or {}).get("services") or {}}
        return [s for s in conf if norm_service(s) in discovered]

    async def _async_update_data(self) -> dict[str, Any]:
        """分档采集：系统档（system/interfaces/storage/services 组）+ 终端档（clients 组）。

        - 每档按各自的刷新间隔轮询，未到间隔复用上次数据
        - 分组被关闭的组不采集，保留旧缓存（对应实体已被清理）
        """
        api = self.api
        frag = {
            k: (dict(v) if isinstance(v, dict) else v) for k, v in self._frag.items()
        }
        try:
            # ---------------- 系统档 ----------------
            sys_due = self._tier_due("system", self.system_interval)

            if self.group_enabled(GROUP_SYSTEM) and sys_due:
                info = await api.get_system_info()
                memory = info.get("memory", {}) or {}
                load = info.get("load", [0, 0, 0])
                total = memory.get("total", 0) or 1
                free = memory.get("available", memory.get("free", 0)) or 0
                mem_pct = round((total - free) / total * 100, 1)

                # CPU 使用率：两次采集之间 /proc/stat 差值
                cpu_pct: float | None = None
                cpu_times = await api.get_cpu_times()
                if cpu_times and self._prev_cpu:
                    dt = cpu_times[0] - self._prev_cpu[0]
                    di = cpu_times[1] - self._prev_cpu[1]
                    if dt > 0:
                        cpu_pct = round(max(0.0, min(100.0, (1 - di / dt) * 100)), 1)
                if cpu_times:
                    self._prev_cpu = cpu_times

                # CPU 温度：thermal_zone / hwmon，读不到（VM、无传感器硬件）返回 None
                cpu_temp = await api.get_cpu_temperature()
                wan_latency = await api.get_wan_latency()

                board = await api.get_board()
                release = (board.get("release", {}) or {}) if board else {}
                if release.get("distribution"):
                    self.model = release["distribution"]
                self.sw_version = release.get("version")
                hostname = (info.get("hostname", "") or "").strip()
                if hostname:
                    self.hostname = hostname

                swap = info.get("swap", {}) or {}

                def ld(val: Any, i: int) -> float:
                    return round(
                        (val[i] if isinstance(val, list) and len(val) > i else 0) / 65536, 2
                    )

                frag["system"] = {
                    "uptime": info.get("uptime", 0),
                    "cpu_pct": cpu_pct,
                    "cpu_temp": cpu_temp,
                    "load_1m": ld(load, 0),
                    "load_5m": ld(load, 1),
                    "load_15m": ld(load, 2),
                    "memory_pct": mem_pct,
                    "memory_total": total,
                    "memory_free": memory.get("free", 0),
                    "memory_available": memory.get("available", 0),
                    "memory_cached": memory.get("cached", 0),
                    "memory_buffers": memory.get("buffered", 0),
                    "memory_shared": memory.get("shared", 0),
                    "swap_total": swap.get("total", 0),
                    "swap_free": swap.get("free", 0),
                    "hostname": self.hostname,
                    "kernel": board.get("kernel"),
                    "board_system": board.get("system"),
                    "board_model": board.get("model"),
                    "firmware": f"{release.get('distribution', '')} {release.get('version', '')}".strip()
                    or None,
                    "wan_latency": wan_latency,
                }

            if self.group_enabled(GROUP_INTERFACES) and sys_due:
                interfaces = await api.get_interfaces()
                iface_map: dict[str, dict[str, Any]] = {}
                own_ips: set[str] = set()
                for i in interfaces:
                    name = i.get("interface", "")
                    ips = [a.get("address") for a in i.get("ipv4-address", [])]
                    ipv4 = ips[0] if ips else None
                    iface_map[name] = {
                        "up": bool(i.get("up", False)),
                        "ipv4": ipv4,
                        "proto": i.get("proto", ""),
                    }
                    if ipv4:
                        own_ips.add(ipv4)

                net_devices = await api.get_network_devices()
                speeds: dict[str, int] = {}
                net_stats: dict[str, dict[str, int]] = {}
                for name, st in net_devices.items():
                    speeds[name] = self._parse_speed(st)
                    stats = st.get("statistics", {}) if isinstance(st, dict) else {}
                    net_stats[name] = {
                        "rx_bytes": int(stats.get("rx_bytes", 0) or 0),
                        "tx_bytes": int(stats.get("tx_bytes", 0) or 0),
                        "rx_packets": int(stats.get("rx_packets", 0) or 0),
                        "tx_packets": int(stats.get("tx_packets", 0) or 0),
                        "rx_errors": int(stats.get("rx_errors", 0) or 0),
                        "tx_errors": int(stats.get("tx_errors", 0) or 0),
                    }

                # 无线接口运行状态（有无线硬件才有内容，与主/旁模式无关）
                wifi_radios = await api.get_wifi_radios()

                frag["interfaces"] = {
                    "interfaces": iface_map,
                    "network_devices": net_devices,
                    "speeds": speeds,
                    "net_stats": net_stats,
                    "wifi_radios": wifi_radios,
                    "own_ips": own_ips,
                }

            if self.group_enabled(GROUP_STORAGE) and sys_due:
                frag["storage"] = {"disks": await api.get_disks()}

            if self.group_enabled(GROUP_SERVICES) and sys_due:
                frag["services"] = {
                    "services": await api.get_services(),
                    "proxy": await api.get_proxy_status(),
                }

            # ---------------- 终端档 ----------------
            cli_due = self._tier_due("clients", self.clients_interval)
            if self.group_enabled(GROUP_CLIENTS) and cli_due:
                conntrack = await api.get_conntrack()
                routed_ips = await api.get_conntrack_clients()
                # 剔除路由器自身各接口 IP（LAN/VPN/docker），它们不是「接入设备」
                own_ips = set(frag.get("interfaces", {}).get("own_ips") or set())
                routed_ips -= own_ips

                wifi_assoc = await api.get_wifi_assoc()
                wireless: dict[str, Any] = {}
                wan: dict[str, Any] = {}
                if self.is_main:
                    wireless = await api.get_wireless()
                    iface_map = frag.get("interfaces", {}).get("interfaces", {})
                    for name in ("wan", "wan6", "pppoe-wan"):
                        if name in iface_map:
                            wan = iface_map[name]
                            break

                arp_clients = await api.get_arp_clients(self._lan_device_set())
                clients = self._apply_tracker_policy(arp_clients, routed_ips)
                # 把无线详情（信号/速率/接入时长）并入对应终端
                for mac, client in clients.items():
                    wifi = wifi_assoc.get(mac)
                    if wifi:
                        client.update({k: v for k, v in wifi.items() if v is not None})

                frag["clients"] = {
                    "conntrack": conntrack,
                    "routed_ips": routed_ips,
                    "wireless": wireless,
                    "wan": wan,
                    "clients": clients,
                    "arp_total": len(arp_clients),
                }

        except IStoreOSAuthError as err:
            # 路由器改了密码导致 ubus 登录失败：拉起重新认证，让用户只改密码，
            # 不用删掉集成重建（此前只会一直抛 UpdateFailed，实体永久不可用）
            self._start_reauth()
            raise UpdateFailed(f"认证失败: {err}") from err
        except IStoreOSError as err:
            raise UpdateFailed(f"采集失败: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"采集异常: {err}") from err

        # 全部成功才落缓存，失败时 HA 保留上一轮完整数据
        self._reauth_started = False
        self._frag = frag
        sys = frag.get("system", {})
        ifs = frag.get("interfaces", {})
        sto = frag.get("storage", {})
        svc = frag.get("services", {})
        cli = frag.get("clients", {})
        return {
            "system": sys,
            "wan_latency": sys.get("wan_latency"),
            "interfaces": ifs.get("interfaces", {}),
            "network_devices": ifs.get("network_devices", {}),
            "speeds": ifs.get("speeds", {}),
            "net_stats": ifs.get("net_stats", {}),
            "wifi_radios": ifs.get("wifi_radios", {}),
            "disks": sto.get("disks", []),
            "services": svc.get("services", {}),
            "proxy": svc.get("proxy"),
            "conntrack": cli.get("conntrack", {"current": 0, "max": 0}),
            "routed_ips": cli.get("routed_ips", set()),
            "wireless": cli.get("wireless", {}),
            "wan": cli.get("wan", {}),
            "clients": cli.get("clients", {}),
            "arp_total": cli.get("arp_total", 0),
            "mode": self.mode,
        }

    @staticmethod
    def _parse_speed(st: dict[str, Any]) -> int:
        raw = st.get("speed")
        if isinstance(raw, str):
            digits = "".join(c for c in raw if c.isdigit())
            return int(digits) if digits else 0
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return 0

    def _lan_device_set(self) -> set[str]:
        raw = str(self._opt(CONF_LAN_DEVICES, "") or "")
        devices = {d.strip() for d in raw.split(",") if d.strip()}
        return devices

    def _apply_tracker_policy(
        self,
        arp_clients: list[dict[str, Any]],
        routed_ips: set[str],
    ) -> dict[str, Any]:
        """按追踪策略过滤客户端，并做离线宽限。

        默认（track_all=False）只追踪「真正走旁路由」的设备：conntrack
        里有它对外转发的记录；只连本机 DNS/AGH 的设备不算。
        track_all=True 时追踪 ARP 表里所有设备。
        CONF_TRACKERS 手动指定的 MAC 永远包含。
        """
        track_all = bool(self._opt(CONF_TRACK_ALL, DEFAULT_TRACK_ALL))
        trackers = self._opt(CONF_TRACKERS, {}) or {}
        if not isinstance(trackers, dict):
            trackers = {}
        grace_min = int(self._opt(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE))
        grace = max(grace_min, 0) * 60
        now = time.monotonic()
        online = {normalize_mac(c["mac"]): c for c in arp_clients}
        manual = {normalize_mac(m) for m in trackers}
        if track_all:
            selected = set(online)
        else:
            selected = {m for m, c in online.items() if c.get("ip") in routed_ips}
            selected |= manual & set(online)

        result: dict[str, Any] = {}
        for mac in selected:
            if mac in online:
                self._last_seen[mac] = now
                client = dict(online[mac])
                client["routed"] = client.get("ip") in routed_ips
                conf = trackers.get(mac) or trackers.get(mac.upper()) or {}
                if isinstance(conf, dict) and conf.get("name"):
                    client["name"] = conf["name"]
                else:
                    # 命名优先级（借鉴 fujr）：ipv4 用 IP、mac 用 MAC，缺项时回退另一个
                    if str(self._opt(CONF_NAME_PRIORITY, DEFAULT_NAME_PRIORITY)) == "mac":
                        base = mac
                    else:
                        base = client.get("ip") or mac
                    client["name"] = f"终端 {base}"
                result[mac] = client
                continue
            if grace and mac in self._last_seen and now - self._last_seen[mac] < grace:
                prev = (self.data or {}).get("clients", {}).get(mac)
                if prev:
                    result[mac] = {**prev, "offline_buffering": True}
        return result
