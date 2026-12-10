"""iStoreOS Router 数据协调器：一次采集，按运行模式清洗数据。

数据源：ubus JSON-RPC + file.exec（系统 / 网口 / 磁盘 / 服务 / ARP 客户端）。
主/旁路由按 options.router_mode 产出不同数据子集。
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

    @property
    def is_main(self) -> bool:
        return self.mode == MODE_MAIN

    @property
    def device_name(self) -> str:
        return "系统概览"

    def _opt(self, key: str, default: Any = None) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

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
            proxy = await api.get_proxy_status()
            wan_latency = await api.get_wan_latency()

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

            # ARP 客户端（设备追踪数据源）
            arp_clients = await api.get_arp_clients(self._lan_device_set())
            clients = self._apply_tracker_policy(arp_clients)

            # 设备名 / 型号 / 固件版本
            board = await api.get_board()
            if board:
                self.model = (board.get("release", {}) or {}).get("distribution") or "iStoreOS"
                self.sw_version = (board.get("release", {}) or {}).get("version")
            hostname = (info.get("hostname", "") or "").strip()
            if hostname:
                self.hostname = hostname

        except IStoreOSError as err:
            raise UpdateFailed(f"采集失败: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"采集异常: {err}") from err

        def ld(val: Any, i: int) -> float:
            return round((val[i] if isinstance(val, list) and len(val) > i else 0) / 65536, 2)

        return {
            "system": {
                "uptime": info.get("uptime", 0),
                "load_1m": ld(load, 0),
                "load_5m": ld(load, 1),
                "load_15m": ld(load, 2),
                "memory_pct": mem_pct,
                "memory_total": total,
                "memory_free": free,
                "memory_available": memory.get("available", 0),
                "memory_cached": memory.get("cached", 0),
                "memory_buffers": memory.get("buffered", 0),
                "swap_total": (info.get("swap", {}) or {}).get("total", 0),
                "hostname": self.hostname,
            },
            "interfaces": iface_map,
            "network_devices": net_devices,
            "speeds": speeds,
            "net_stats": net_stats,
            "disks": disks,
            "services": services,
            "proxy": proxy,
            "conntrack": conntrack,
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

    def _apply_tracker_policy(self, arp_clients: list[dict[str, Any]]) -> dict[str, Any]:
        """按追踪策略过滤 ARP 客户端，并做离线宽限。

        返回 {mac: client}。name 来自手动配置 CONF_TRACKERS，缺省用 IP。
        """
        track_all = bool(self._opt(CONF_TRACK_ALL, DEFAULT_TRACK_ALL))
        trackers = self._opt(CONF_TRACKERS, {}) or {}
        if not isinstance(trackers, dict):
            trackers = {}
        grace_min = int(self._opt(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE))
        grace = max(grace_min, 0) * 60
        now = time.monotonic()
        online = {normalize_mac(c["mac"]): c for c in arp_clients}
        selected = set(online) if track_all else {normalize_mac(m) for m in trackers}

        result: dict[str, Any] = {}
        for mac in selected:
            if mac in online:
                self._last_seen[mac] = now
                client = dict(online[mac])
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
