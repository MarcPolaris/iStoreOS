"""iStoreOS Router 数据协调器：一次采集，按运行模式清洗数据。

数据源：ubus JSON-RPC + file.exec（系统 / 网口 / 磁盘 / 服务 / ARP / conntrack）。
主/旁路由按 options.router_mode 产出不同数据子集。

接入设备精准判断：只把 conntrack 里「确实经本机转发到外网」的设备算作
走旁路由的终端（网关=.2）；只连本机服务（DNS/AGH）的不算。
"""
from __future__ import annotations

import fnmatch
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import IStoreOSApi, IStoreOSAuthError
from .const import (
    ALL_GROUPS,
    CONF_CLIENTS_SCAN_INTERVAL,
    CONF_ENABLED_GROUPS,
    CONF_ENABLED_SERVICES,
    CONF_EXCLUDE_INTERFACES,
    CONF_HIDE_UNAVAILABLE,
    CONF_LAN_DEVICES,
    CONF_LATENCY_TARGET,
    CONF_NAME_PRIORITY,
    CONF_OFFLINE_GRACE,
    CONF_ROUTER_MODE,
    CONF_SCAN_INTERVAL,
    CONF_SYSTEM_SCAN_INTERVAL,
    CONF_TRACK_ALL,
    CONF_TRACKERS,
    DEFAULT_CLIENTS_SCAN_INTERVAL,
    DEFAULT_HIDE_UNAVAILABLE,
    DEFAULT_LATENCY_TARGET,
    DEFAULT_NAME_PRIORITY,
    DEFAULT_OFFLINE_GRACE,
    DEFAULT_ROUTER_MODE,
    DEFAULT_SYSTEM_SCAN_INTERVAL,
    DEFAULT_TRACK_ALL,
    DOMAIN,
    GROUP_CLIENTS,
    GROUP_INTERFACES,
    GROUP_LABELS,
    GROUP_SERVICES,
    GROUP_STORAGE,
    GROUP_SYSTEM,
    HIDDEN_NET_DEVICES,
    LOGGER,
    MODE_MAIN,
    SERVICE_WHITELIST,
    norm_service,
)

# 分组所属的刷新档：同一档的分组一起判定成败、一起重试
TIER_OF: dict[str, str] = {
    GROUP_SYSTEM: "system",
    GROUP_INTERFACES: "system",
    GROUP_STORAGE: "system",
    GROUP_SERVICES: "system",
    GROUP_CLIENTS: "clients",
}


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
        self.distribution = "iStoreOS"
        self.model = "iStoreOS Router"
        self.hw_version: str | None = None
        self.sw_version: str | None = None
        # 终端最近一次「在线」的时刻；离线宽限据此判断
        # 各分组上一轮的数据：某组失败时沿用，终端宽限也从这里取上一轮的终端
        self._frag: dict[str, Any] = {}
        self._last_seen: dict[str, datetime] = {}
        self._prev_cpu: tuple[int, int] | None = None
        # 各档上次成功采集的时刻。与 HA 的时钟走同一个时间源（dt_util.utcnow），
        # 这样定时刷新、离线宽限和 HA 自己的计时一致，也便于测试里拨快时钟
        self._tier_last: dict[str, datetime] = {}
        self._tier_failed: dict[str, bool] = {}
        self._group_errors: dict[str, str] = {}
        self._logged_errors: dict[str, str] = {}
        self._device_info_applied: tuple[Any, ...] | None = None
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

    @property
    def latency_target(self) -> str:
        """网关延迟的探测目标。"""
        return str(self._opt(CONF_LATENCY_TARGET, DEFAULT_LATENCY_TARGET) or DEFAULT_LATENCY_TARGET).strip()

    @property
    def configuration_url(self) -> str:
        """管理页地址：跟随条目里的地址、端口和 SSL 设置。"""
        scheme = "https" if self.api.use_ssl else "http"
        default_port = 443 if self.api.use_ssl else 80
        suffix = "" if self.api.port == default_port else f":{self.api.port}"
        return f"{scheme}://{self.host}{suffix}"

    def _interface_hidden(self, name: str) -> bool:
        """该网口是否不建实体：内置的虚拟设备 + 用户在选项里排除的。"""
        extra = [
            p.strip()
            for p in str(self._opt(CONF_EXCLUDE_INTERFACES, "") or "").split(",")
            if p.strip()
        ]
        return any(fnmatch.fnmatchcase(name, p) for p in (*HIDDEN_NET_DEVICES, *extra))

    def _tier_due(self, tier: str, interval: int) -> bool:
        last = self._tier_last.get(tier)
        return last is None or dt_util.utcnow() - last >= timedelta(seconds=interval)

    def _tier_done(self, tier: str, failed: bool) -> None:
        """记录一档的结果：失败的档不记时间，下一次心跳立即重试。"""
        self._tier_failed[tier] = failed
        if not failed:
            self._tier_last[tier] = dt_util.utcnow()

    @property
    def configured_services(self) -> list[str]:
        """配置界面勾选的服务名（原样；旧配置没有该字段时用默认白名单）。

        一项都没勾是用户的选择，按空处理，不回退到白名单。
        """
        conf = self._opt(CONF_ENABLED_SERVICES)
        if conf is None:
            return list(SERVICE_WHITELIST)
        return list(conf)

    @property
    def enabled_services(self) -> list[str]:
        """勾选且路由器上确实存在的服务（连/下划线等价）。"""
        discovered = {norm_service(n) for n in (self.data or {}).get("services") or {}}
        return [s for s in self.configured_services if norm_service(s) in discovered]

    def invalidate_tier(self, tier: str) -> None:
        """让某一档在下一次心跳立即重新采集。

        服务启停、无线开关之后调用：不等轮询间隔就能读到路由器的实际状态。
        """
        self._tier_last.pop(tier, None)

    def service_real_name(self, name: str) -> str:
        """配置里的服务写法 -> 路由器上的真实服务名（连字符/下划线等价），查不到原样返回。"""
        for real in (self.data or {}).get("services") or {}:
            if norm_service(real) == norm_service(name):
                return real
        return name

    def _device_info(self) -> tuple[Any, ...]:
        return (self.model, self.hw_version, self.sw_version)

    def mark_device_info_applied(self) -> None:
        """主设备已按当前信息创建（由 __init__.py 调用），之后的轮询只在变化时更新。"""
        self._device_info_applied = self._device_info()

    def _refresh_device_info(self) -> None:
        """固件升级后把型号/版本同步到主设备，不必重启 HA。"""
        current = self._device_info()
        if current == self._device_info_applied or not self.device_id:
            return
        kwargs: dict[str, Any] = {"model": self.model, "sw_version": self.sw_version}
        if self.hw_version:
            kwargs["hw_version"] = self.hw_version
        dr.async_get(self.hass).async_update_device(self.device_id, **kwargs)
        self._device_info_applied = current

    async def _async_update_data(self) -> dict[str, Any]:
        """分档采集：系统档（system/interfaces/storage/services 组）+ 终端档（clients 组）。

        - 每档按各自的刷新间隔轮询，未到间隔复用上次数据
        - 分组被关闭的组不采集，保留旧缓存（对应实体已被清理）
        - 某一组采集失败不拖垮整轮：该组沿用上一轮数据并记入 errors，对应实体
          显示不可用；该档下一次心跳就重试，不会出现失败被另一档的成功盖住
        - 认证失败，或所有已启用的档都处于失败状态时抛 UpdateFailed
        """
        frag = {
            k: (dict(v) if isinstance(v, dict) else v) for k, v in self._frag.items()
        }
        attempted: dict[str, bool] = {}

        async def run(group: str, collector: Any) -> None:
            try:
                await collector()
            except IStoreOSAuthError:
                raise
            except Exception as err:  # noqa: BLE001 - 单组失败只影响该组
                self._group_errors[group] = f"{type(err).__name__}: {err}"
                attempted[group] = False
                return
            self._group_errors.pop(group, None)
            self._logged_errors.pop(group, None)
            attempted[group] = True

        try:
            sys_due = self._tier_due("system", self.system_interval)
            cli_due = self._tier_due("clients", self.clients_interval)

            if self.group_enabled(GROUP_SYSTEM) and sys_due:
                await run(GROUP_SYSTEM, lambda: self._collect_system(frag))
            if self.group_enabled(GROUP_INTERFACES) and sys_due:
                await run(GROUP_INTERFACES, lambda: self._collect_interfaces(frag))
            if self.group_enabled(GROUP_STORAGE) and sys_due:
                await run(GROUP_STORAGE, lambda: self._collect_storage(frag))
            if self.group_enabled(GROUP_SERVICES) and sys_due:
                await run(GROUP_SERVICES, lambda: self._collect_services(frag))
            if self.group_enabled(GROUP_CLIENTS) and cli_due:
                await run(GROUP_CLIENTS, lambda: self._collect_clients(frag))

            for tier, due in (("system", sys_due), ("clients", cli_due)):
                if not due:
                    continue
                enabled = [g for g in ALL_GROUPS if TIER_OF[g] == tier and self.group_enabled(g)]
                failed = any(attempted.get(g) is False for g in enabled)
                self._tier_done(tier, failed)

        except IStoreOSAuthError as err:
            # 路由器改了密码导致 ubus 登录失败：拉起重新认证，让用户只改密码，
            # 不用删掉集成重建（此前只会一直抛 UpdateFailed，实体永久不可用）
            self._start_reauth()
            raise UpdateFailed(f"认证失败: {err}") from err

        errors = dict(self._group_errors)
        enabled_groups = [g for g in ALL_GROUPS if self.group_enabled(g)]
        tiers = {TIER_OF[g] for g in enabled_groups}
        if tiers and all(self._tier_failed.get(t) for t in tiers):
            # 整台路由器都读不到（断网、关机）：交给 HA 标记失败并按常规重试
            raise UpdateFailed(
                "采集失败: "
                + "; ".join(f"{g}: {errors[g]}" for g in enabled_groups if g in errors)
            )

        # 部分失败：只在错误信息变化时记一条日志，避免每轮重复刷屏
        for group, message in errors.items():
            if self._logged_errors.get(group) != message:
                LOGGER.warning(
                    "%s 采集失败，该组实体暂时不可用，其它分组照常刷新: %s",
                    GROUP_LABELS.get(group, group),
                    message,
                )
                self._logged_errors[group] = message

        # 全部落缓存；失败的分组保留的是上一轮的数据（对应实体不可用）
        self._reauth_started = False
        self._frag = frag
        sys = frag.get("system", {})
        ifs = frag.get("interfaces", {})
        sto = frag.get("storage", {})
        svc = frag.get("services", {})
        cli = frag.get("clients", {})
        interfaces = ifs.get("interfaces", {})
        # 主路由的 WAN 逻辑接口：随接口组一起采集，优先取已连接的那个
        wan: dict[str, Any] = {}
        for name in ("wan", "wan6", "pppoe-wan"):
            if name in interfaces and interfaces[name].get("up"):
                wan = interfaces[name]
                break
        else:
            for name in ("wan", "wan6", "pppoe-wan"):
                if name in interfaces:
                    wan = interfaces[name]
                    break
        return {
            "system": sys,
            "wan_latency": sys.get("wan_latency"),
            "interfaces": interfaces,
            "network_devices": ifs.get("network_devices", {}),
            "speeds": ifs.get("speeds", {}),
            "net_stats": ifs.get("net_stats", {}),
            "wifi_radios": ifs.get("wifi_radios", {}),
            "disks": sto.get("disks", []),
            "services": svc.get("services", {}),
            "conntrack": cli.get("conntrack", {"current": 0, "max": 0}),
            "routed_ips": cli.get("routed_ips", set()),
            "wireless": cli.get("wireless", {}),
            "wan": wan,
            "clients": cli.get("clients", {}),
            "arp_total": cli.get("arp_total", 0),
            "wifi_client_count": cli.get("wifi_client_count", 0),
            "wifi_enabled": cli.get("wifi_enabled"),
            "mode": self.mode,
            "errors": errors,
        }

    async def _collect_system(self, frag: dict[str, Any]) -> None:
        api = self.api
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
        wan_latency = await api.get_wan_latency(self.latency_target)

        board = await api.get_board()
        release = (board.get("release", {}) or {}) if board else {}
        if release.get("distribution"):
            self.distribution = release["distribution"]
        # 设备信息：型号用硬件型号，版本带上修订号，固件升级后会跟着变
        self.model = board.get("model") or self.distribution
        self.hw_version = board.get("system")
        self.sw_version = (
            release.get("description")
            or " ".join(filter(None, (self.distribution, release.get("version"))))
            or None
        )

        swap = info.get("swap", {}) or {}

        def ld(val: Any, i: int) -> float:
            return round(
                (val[i] if isinstance(val, list) and len(val) > i else 0) / 65536, 2
            )

        # 上次启动时间：uptime 只精确到秒，同一台机器没重启时沿用第一次算出的值，
        # 否则每轮都有 ±1 秒的抖动
        boot = dt_util.utcnow() - timedelta(seconds=int(info.get("uptime", 0) or 0))
        prev_boot = (frag.get("system") or {}).get("boot_time")
        if isinstance(prev_boot, datetime) and abs((boot - prev_boot).total_seconds()) < 180:
            boot = prev_boot

        frag["system"] = {
            "uptime": info.get("uptime", 0),
            "boot_time": boot,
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
        self._refresh_device_info()

    async def _collect_interfaces(self, frag: dict[str, Any]) -> None:
        api = self.api
        interfaces = await api.get_interfaces()
        iface_map: dict[str, dict[str, Any]] = {}
        own_ips: set[str] = set()
        for i in interfaces:
            name = i.get("interface", "")
            # 回环等内置逻辑接口不建实体（loopback 的 IP 是 127.0.0.1，没有意义）
            if self._interface_hidden(name) or self._interface_hidden(
                i.get("l3_device") or i.get("device") or ""
            ):
                continue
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
        # 回环、内核自带的虚拟设备以及用户排除的网口不建实体
        for name in [n for n in net_devices if self._interface_hidden(n)]:
            del net_devices[name]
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

    async def _collect_storage(self, frag: dict[str, Any]) -> None:
        frag["storage"] = {"disks": await self.api.get_disks()}

    async def _collect_services(self, frag: dict[str, Any]) -> None:
        frag["services"] = {"services": await self.api.get_services()}

    async def _collect_clients(self, frag: dict[str, Any]) -> None:
        api = self.api
        conntrack = await api.get_conntrack()
        routed_ips = await api.get_conntrack_clients()
        # 剔除路由器自身各接口 IP（LAN/VPN/docker），它们不是「接入设备」
        own_ips = set(frag.get("interfaces", {}).get("own_ips") or set())
        routed_ips -= own_ips

        wifi_assoc = await api.get_wifi_assoc()
        # 主路由：无线总开关状态（network.wireless status），WAN 状态随接口组采集
        wireless: dict[str, Any] = {}
        if self.is_main:
            wireless = await api.get_wireless()

        arp_clients = await api.get_arp_clients(self._lan_device_set())
        clients = self._apply_tracker_policy(arp_clients, routed_ips)
        # 把无线详情（信号/速率/接入时长）并入对应终端
        for mac, client in clients.items():
            wifi = wifi_assoc.get(mac)
            if wifi:
                client.update({k: v for k, v in wifi.items() if v is not None})

        # 无线总开关的状态：任一 radio 没被 disabled 即为开。
        # 旧版 netifd 把 SSID 接口也放在顶层（config 里有 mode），只认 radio。
        wifi_enabled: bool | None = None
        radios = [
            v
            for v in wireless.values()
            if isinstance(v, dict) and "mode" not in (v.get("config") or {})
        ]
        if radios:
            wifi_enabled = any(not r.get("disabled") for r in radios)

        frag["clients"] = {
            "conntrack": conntrack,
            "routed_ips": routed_ips,
            "wireless": wireless,
            "clients": clients,
            "arp_total": len(arp_clients),
            "wifi_client_count": len(wifi_assoc),
            "wifi_enabled": wifi_enabled,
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
        return {d.strip() for d in raw.split(",") if d.strip()}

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

        刚离开集合的终端在 CONF_OFFLINE_GRACE 分钟内继续保留（标记
        offline_buffering，追踪器仍显示在家）；过了宽限才从集合里消失。
        """
        track_all = bool(self._opt(CONF_TRACK_ALL, DEFAULT_TRACK_ALL))
        trackers = self._opt(CONF_TRACKERS, {}) or {}
        if not isinstance(trackers, dict):
            trackers = {}
        grace_min = int(self._opt(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE))
        grace = timedelta(minutes=max(grace_min, 0))
        now = dt_util.utcnow()
        online = {normalize_mac(c["mac"]): c for c in arp_clients}
        manual = {normalize_mac(m) for m in trackers}
        if track_all:
            selected = set(online)
        else:
            selected = {m for m, c in online.items() if c.get("ip") in routed_ips}
            selected |= manual & set(online)

        result: dict[str, Any] = {}
        for mac in selected:
            self._last_seen[mac] = now
            client = dict(online[mac])
            client["routed"] = client.get("ip") in routed_ips
            conf = trackers.get(mac) or trackers.get(mac.upper()) or {}
            if isinstance(conf, dict) and conf.get("name"):
                client["name"] = conf["name"]
            else:
                # 命名优先级：ipv4 用 IP、mac 用 MAC，缺项时回退另一个
                if str(self._opt(CONF_NAME_PRIORITY, DEFAULT_NAME_PRIORITY)) == "mac":
                    base = mac
                else:
                    base = client.get("ip") or mac
                client["name"] = f"终端 {base}"
            result[mac] = client

        # 宽限期：上次还在、这次刚不见的终端沿用上一轮数据，继续算在家
        prev_clients = (self._frag.get("clients") or {}).get("clients") or {}
        for mac, seen in self._last_seen.items():
            if mac in result or now - seen >= grace:
                continue
            prev = prev_clients.get(mac)
            if prev:
                result[mac] = {**prev, "offline_buffering": True}
        # 离开很久的记录没有保留价值
        for mac in [m for m, t in self._last_seen.items() if now - t > grace + timedelta(hours=1)]:
            self._last_seen.pop(mac, None)
        return result
