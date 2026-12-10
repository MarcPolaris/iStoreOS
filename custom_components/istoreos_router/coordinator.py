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

from .api import IStoreOSApi, IStoreOSError
from .const import (
    CONF_LAN_DEVICES,
    CONF_OFFLINE_GRACE,
    CONF_ROUTER_MODE,
    CONF_SCAN_INTERVAL,
    CONF_TRACK_ALL,
    CONF_TRACKERS,
    DEFAULT_OFFLINE_GRACE,
    DEFAULT_ROUTER_MODE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TRACK_ALL,
    DOMAIN,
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
            name=f"{DOMAIN}_{entry.data.get('host', 'istoreos')}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.entry = entry
        self.api = api
        self.host = entry.data.get("host", "")
        self.mode: str = entry.options.get(CONF_ROUTER_MODE, DEFAULT_ROUTER_MODE)
        self.device_id: str | None = None
        self.hostname = "iStoreOS"
        self.model = "iStoreOS"
        self.sw_version: str | None = None
        self._last_seen: dict[str, float] = {}
        self._prev_cpu: tuple[int, int] | None = None

    @property
    def is_main(self) -> bool:
        return self.mode == MODE_MAIN

    @property
    def device_name(self) -> str:
        return "系统概览"

    def _opt(self, key: str, default: Any = None) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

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
        api = self.api
        try:
            info = await api.get_system_info()
            memory = info.get("memory", {}) or {}
            load = info.get("load", [0, 0, 0])
            total = memory.get("total", 0) or 1
            free = memory.get("available", memory.get("free", 0)) or 0
            mem_pct = round((total - free) / total * 100, 1)

            interfaces = await api.get_interfaces()
            iface_map: dict[str, dict[str, Any]] = {}
            for i in interfaces:
                name = i.get("interface", "")
                ips = [a.get("address") for a in i.get("ipv4-address", [])]
                iface_map[name] = {
                    "up": bool(i.get("up", False)),
                    "ipv4": ips[0] if ips else None,
                    "proto": i.get("proto", ""),
                }

            disks = await api.get_disks()
            services = await api.get_services()
            net_devices = await api.get_network_devices()
            conntrack = await api.get_conntrack()
            routed_ips = await api.get_conntrack_clients()
            # 剔除路由器自身各接口 IP（LAN/VPN/docker），它们不是「接入设备」
            own_ips: set[str] = set()
            for m in iface_map.values():
                if m.get("ipv4"):
                    own_ips.add(m["ipv4"])
            routed_ips -= own_ips
            proxy = await api.get_proxy_status()
            wan_latency = await api.get_wan_latency()

            # CPU 使用率：两次轮询之间 /proc/stat 差值
            cpu_pct: float | None = None
            cpu_times = await api.get_cpu_times()
            if cpu_times and self._prev_cpu:
                dt = cpu_times[0] - self._prev_cpu[0]
                di = cpu_times[1] - self._prev_cpu[1]
                if dt > 0:
                    cpu_pct = round(max(0.0, min(100.0, (1 - di / dt) * 100)), 1)
            if cpu_times:
                self._prev_cpu = cpu_times

            # 网口速率 + 收发统计（network.device status 里的 statistics）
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

            # 无线 / WAN：主路由模式才采集
            wireless: dict[str, Any] = {}
            wan: dict[str, Any] = {}
            if self.is_main:
                wireless = await api.get_wireless()
                for name in ("wan", "wan6", "pppoe-wan"):
                    if name in iface_map:
                        wan = iface_map[name]
                        break

            # ARP 客户端（IP + MAC + 接口）
            arp_clients = await api.get_arp_clients(self._lan_device_set())
            clients = self._apply_tracker_policy(arp_clients, routed_ips)

            # 设备名 / 型号 / 固件版本 / 内核
            board = await api.get_board()
            release = (board.get("release", {}) or {}) if board else {}
            if release.get("distribution"):
                self.model = release["distribution"]
            self.sw_version = release.get("version")
            hostname = (info.get("hostname", "") or "").strip()
            if hostname:
                self.hostname = hostname

        except IStoreOSError as err:
            raise UpdateFailed(f"采集失败: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"采集异常: {err}") from err

        def ld(val: Any, i: int) -> float:
            return round((val[i] if isinstance(val, list) and len(val) > i else 0) / 65536, 2)

        swap = info.get("swap", {}) or {}
        return {
            "system": {
                "uptime": info.get("uptime", 0),
                "cpu_pct": cpu_pct,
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
            },
            "interfaces": iface_map,
            "network_devices": net_devices,
            "speeds": speeds,
            "net_stats": net_stats,
            "disks": disks,
            "services": services,
            "proxy": proxy,
            "conntrack": conntrack,
            "routed_ips": routed_ips,
            "wan_latency": wan_latency,
            "wireless": wireless,
            "wan": wan,
            "clients": clients,
            "arp_total": len(arp_clients),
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
                    client["name"] = f"终端 {client['ip']}"
                result[mac] = client
                continue
            if grace and mac in self._last_seen and now - self._last_seen[mac] < grace:
                prev = (self.data or {}).get("clients", {}).get(mac)
                if prev:
                    result[mac] = {**prev, "offline_buffering": True}
        return result
