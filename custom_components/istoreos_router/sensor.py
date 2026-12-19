"""iStoreOS 传感器：系统 / 网口 / 磁盘 / 连接 / 终端。

按子设备分组：
- 系统概览（主设备）：运行时长、上次启动时间、CPU 使用率、负载、内存明细、swap、
  主机名、内核版本、主板型号、固件、网关延迟
- 网络接口（一个设备）：各网口 IP、协商速率、收发字节、收发包、错误数；主路由另加 WAN IP
- 存储（一个设备）：各挂载点占用/总量/已用/可用
- 终端监控：在线终端数（走旁路由的设备）、连接数

每个传感器声明自己的数据分组（group）：该组这一轮采集失败时它显示不可用，
其它组的实体照常刷新。网口/无线/挂载点是运行中出现的，刷新后自动补建。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfInformation
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    GROUP_CLIENTS,
    GROUP_INTERFACES,
    GROUP_STORAGE,
    GROUP_SYSTEM,
)
from .coordinator import IStoreOSCoordinator
from .entity import (
    IStoreOSEntity,
    clients_device,
    interfaces_device,
    pick,
    storage_device,
    system_device,
)


@dataclass(frozen=True, kw_only=True)
class IStoreOSSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]
    name_en: str | None = None
    # 数据来自哪个分组：该组采集失败时实体不可用（默认 system）
    group: str = GROUP_SYSTEM


def _format_duration(seconds: Any) -> str | None:
    """秒数格式化：≥1 天显示「X天 X小时」，不足 1 天显示「X小时」，不足 1 小时显示「X分钟」。"""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return None
    if total < 0:
        return None
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}天 {hours}小时"
    if hours:
        return f"{hours}小时"
    return f"{minutes}分钟"


SYSTEM_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="uptime", name="运行时长", name_en="Uptime", icon="mdi:clock-outline",
        value_fn=lambda d: _format_duration(d["system"].get("uptime", 0)),
    ),
    IStoreOSSensorDescription(
        key="boot_time", name="上次启动时间", name_en="Last boot", icon="mdi:clock-start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: d["system"].get("boot_time"),
    ),
    IStoreOSSensorDescription(
        key="cpu_pct", name="CPU 使用率", name_en="CPU usage", icon="mdi:cpu-64-bit",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("cpu_pct"),
    ),
    IStoreOSSensorDescription(
        key="load_1m", name="1 分钟负载", name_en="1-minute load", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_1m", 0),
    ),
    IStoreOSSensorDescription(
        key="load_5m", name="5 分钟负载", name_en="5-minute load", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_5m", 0),
    ),
    IStoreOSSensorDescription(
        key="load_15m", name="15 分钟负载", name_en="15-minute load", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_15m", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_pct", name="内存使用率", name_en="Memory usage", icon="mdi:memory",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("memory_pct", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_total", name="总内存", name_en="Total memory", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_total", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_free", name="可用内存", name_en="Available memory", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_available", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_buffers", name="缓冲内存", name_en="Buffers", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_buffers", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_shared", name="共享内存", name_en="Shared memory", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_shared", 0),
    ),
    IStoreOSSensorDescription(
        key="swap_total", name="总交换空间", name_en="Total swap", icon="mdi:database",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("swap_total", 0),
    ),
    IStoreOSSensorDescription(
        key="swap_free", name="可用交换空间", name_en="Available swap", icon="mdi:database",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("swap_free", 0),
    ),
    IStoreOSSensorDescription(
        key="conntrack", name="连接数", name_en="Connections", icon="mdi:transmission-tower",
        state_class=SensorStateClass.MEASUREMENT,
        group=GROUP_CLIENTS,
        value_fn=lambda d: d["conntrack"].get("current", 0),
    ),
    IStoreOSSensorDescription(
        key="conntrack_max", name="连接跟踪上限", name_en="Conntrack limit", icon="mdi:transmission-tower",
        group=GROUP_CLIENTS,
        value_fn=lambda d: d["conntrack"].get("max", 0),
    ),
    IStoreOSSensorDescription(
        key="wan_latency", name="网关延迟", name_en="Gateway latency", icon="mdi:speedometer",
        native_unit_of_measurement="ms", device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("wan_latency"),
    ),
    IStoreOSSensorDescription(
        key="hostname", name="主机名", name_en="Hostname", icon="mdi:server-network",
        value_fn=lambda d: d["system"].get("hostname"),
    ),
    IStoreOSSensorDescription(
        key="kernel", name="内核版本", name_en="Kernel", icon="mdi:chip",
        value_fn=lambda d: d["system"].get("kernel"),
    ),
    IStoreOSSensorDescription(
        key="board_system", name="系统", name_en="System", icon="mdi:chip",
        value_fn=lambda d: d["system"].get("board_system"),
    ),
    IStoreOSSensorDescription(
        key="board_model", name="主板型号", name_en="Board model", icon="mdi:chip",
        value_fn=lambda d: d["system"].get("board_model"),
    ),
    IStoreOSSensorDescription(
        key="firmware", name="固件版本", name_en="Firmware", icon="mdi:tag",
        value_fn=lambda d: d["system"].get("firmware"),
    ),
)

MAIN_ONLY_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    # WAN 状态随接口组采集（network.interface dump）
    IStoreOSSensorDescription(
        key="wan_ip", name="WAN 公网 IP", name_en="WAN public IP", icon="mdi:ip-network",
        group=GROUP_INTERFACES,
        value_fn=lambda d: (d.get("wan") or {}).get("ipv4"),
    ),
    # 无线客户端数 = iwinfo assoclist 里的终端数（network.wireless status 里是 radio 和 SSID，不是客户端）
    IStoreOSSensorDescription(
        key="wifi_clients", name="无线客户端数", name_en="Wireless clients", icon="mdi:wifi",
        state_class=SensorStateClass.MEASUREMENT,
        group=GROUP_CLIENTS,
        value_fn=lambda d: d.get("wifi_client_count", 0),
    ),
)

# 在线终端数 = 当前算作「在家」的终端数（含离线宽限期内的），与追踪器的显示保持一致
CLIENTS_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="arp_total", name="在线终端数", name_en="Online clients", icon="mdi:account-network",
        state_class=SensorStateClass.MEASUREMENT,
        group=GROUP_CLIENTS,
        value_fn=lambda d: len(d.get("clients") or {}),
    ),
)

# 可用性探测后动态创建的传感器（数据读不到就不建实体）
CPU_TEMP_SENSOR = IStoreOSSensorDescription(
    key="cpu_temp", name="CPU 温度", name_en="CPU temperature", icon="mdi:thermometer",
    device_class=SensorDeviceClass.TEMPERATURE,
    native_unit_of_measurement="°C",
    state_class=SensorStateClass.MEASUREMENT,
    value_fn=lambda d: d["system"].get("cpu_temp"),
)

# 网口计数类传感器：key -> (中文名, 英文名, 单位, 图标)
STAT_META: tuple[tuple[str, str, str, str | None, str], ...] = (
    ("rx_bytes", "接收流量", "RX traffic", "B", "mdi:download"),
    ("tx_bytes", "发送流量", "TX traffic", "B", "mdi:upload"),
    ("rx_packets", "接收包", "RX packets", None, "mdi:download-network-outline"),
    ("tx_packets", "发送包", "TX packets", None, "mdi:upload-network-outline"),
    ("rx_errors", "接收错误", "RX errors", None, "mdi:alert-circle"),
    ("tx_errors", "发送错误", "TX errors", None, "mdi:alert-circle"),
)

# 磁盘：df -k 的块是 1024 字节，算出来的是 MiB
DISK_META: tuple[tuple[str, str, str, str | None, str], ...] = (
    ("percent", "占用率", "usage", "%", "mdi:harddisk"),
    ("total", "总容量", "total", UnitOfInformation.MEBIBYTES, "mdi:harddisk"),
    ("used", "已用", "used", UnitOfInformation.MEBIBYTES, "mdi:harddisk"),
    ("free", "可用", "available", UnitOfInformation.MEBIBYTES, "mdi:harddisk"),
)


def _new_entities(
    coordinator: IStoreOSCoordinator, added: set[str], dev_if, dev_disk
) -> list[SensorEntity]:
    """当前数据下还没建过的接口/磁盘传感器。

    added 记录已交给 HA 的 unique_id 后缀；网口、无线接口、挂载点是在运行中
    出现的，靠它在每次刷新后补建（已消失的在下次装载时由 __init__ 清理）。
    """
    data = coordinator.data or {}
    entities: list[SensorEntity] = []

    def want(uid: str, make: Callable[[], SensorEntity]) -> None:
        if uid in added:
            return
        added.add(uid)
        entities.append(make())

    if coordinator.group_enabled(GROUP_INTERFACES):
        for name, meta in (data.get("interfaces") or {}).items():
            if meta.get("ipv4"):
                want(
                    f"if_{name}_ip",
                    lambda n=name: InterfaceIpSensor(coordinator, n, dev_if),
                )
        for name in (data.get("speeds") or {}):
            want(
                f"if_{name}_speed",
                lambda n=name: InterfaceSpeedSensor(coordinator, n, dev_if),
            )
        for name, stats in (data.get("net_stats") or {}).items():
            if not stats:
                continue
            for key, label, label_en, unit, icon in STAT_META:
                want(
                    f"if_{name}_{key}",
                    lambda n=name, k=key, l=label, le=label_en, u=unit, i=icon: InterfaceStatSensor(
                        coordinator, n, k, l, le, u, i, dev_if
                    ),
                )
        # 无线接口运行状态：每 radio 一个「信道」传感器，其余状态进属性
        for dev in (data.get("wifi_radios") or {}):
            want(
                f"radio_{dev}_channel",
                lambda d=dev: RadioChannelSensor(coordinator, d, dev_if),
            )
    if coordinator.group_enabled(GROUP_STORAGE):
        for disk in data.get("disks") or []:
            for key, label, label_en, unit, icon in DISK_META:
                want(
                    f"disk_{disk['mount']}_{key}",
                    lambda m=disk["mount"], k=key, l=label, le=label_en, u=unit, i=icon: DiskSensor(
                        coordinator, m, k, l, le, u, i, dev_disk
                    ),
                )
    return entities


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    dev_sys = system_device(coordinator)
    dev_clients = clients_device(coordinator)

    if coordinator.group_enabled(GROUP_SYSTEM):
        for desc in SYSTEM_SENSORS:
            entities.append(IStoreOSSensor(coordinator, desc, dev_sys))

    if coordinator.group_enabled(GROUP_CLIENTS):
        # 终端监控：在线终端数
        for desc in CLIENTS_SENSORS:
            entities.append(IStoreOSSensor(coordinator, desc, dev_clients))

    # CPU 温度：默认「读不到就隐藏」（VM 自动消失）；
    # 用户在选项里关掉「隐藏不可用传感器」时强制创建，显示 unavailable，
    # 以后换了有温度传感器的硬件会自动出值。
    data = coordinator.data or {}
    if coordinator.group_enabled(GROUP_SYSTEM):
        cpu_temp_val = (data.get("system") or {}).get("cpu_temp")
        if not coordinator.hide_unavailable or cpu_temp_val is not None:
            entities.append(IStoreOSSensor(coordinator, CPU_TEMP_SENSOR, dev_sys))

    # 主路由专属：各自跟着自己的数据分组（WAN IP 随接口组，无线客户端数随终端组）
    if coordinator.is_main:
        for desc in MAIN_ONLY_SENSORS:
            if coordinator.group_enabled(desc.group):
                dev = dev_sys if desc.key == "wan_ip" else dev_clients
                entities.append(IStoreOSSensor(coordinator, desc, dev))

    # 网口 / 无线接口 / 磁盘：首次按当前数据全建，之后每次刷新补建新出现的
    added: set[str] = set()
    entities.extend(
        _new_entities(coordinator, added, interfaces_device(coordinator), storage_device(coordinator))
    )
    async_add_entities(entities)

    @callback
    def _sync() -> None:
        new = _new_entities(
            coordinator, added, interfaces_device(coordinator), storage_device(coordinator)
        )
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(_sync))


class IStoreOSSensor(IStoreOSEntity, SensorEntity):
    """通用传感器。"""

    entity_description: IStoreOSSensorDescription

    def __init__(self, coordinator, desc, dev) -> None:
        # 保持 unique_id = key，旧实体自动归位到新子设备，避免残留
        super().__init__(coordinator, desc.key, dev)
        self.entity_description = desc
        self.data_group = desc.group
        if desc.name_en:
            self._attr_name = pick(coordinator.hass, desc.name, desc.name_en)

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)


class InterfaceIpSensor(IStoreOSEntity, SensorEntity):
    data_group = GROUP_INTERFACES

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"if_{name}_ip", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass, f"{name} IP", f"{name} IP"
        )
        self._attr_icon = "mdi:ip-network"

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("interfaces", {}).get(self._name, {}).get("ipv4")


class InterfaceSpeedSensor(IStoreOSEntity, SensorEntity):
    _attr_native_unit_of_measurement = "Mbit/s"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:speedometer"
    data_group = GROUP_INTERFACES

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"if_{name}_speed", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass, f"{name} 协商速率", f"{name} link speed"
        )

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("speeds", {}).get(self._name)


class InterfaceStatSensor(IStoreOSEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    data_group = GROUP_INTERFACES

    def __init__(self, coordinator, name, key, label, label_en, unit, icon, dev) -> None:
        super().__init__(coordinator, f"if_{name}_{key}", dev)
        self._name = name
        self._key = key
        self._attr_name = pick(
            self.coordinator.hass, f"{name} {label}", f"{name} {label_en}"
        )
        self._attr_icon = icon
        if key.endswith("_bytes"):
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        if unit:
            self._attr_native_unit_of_measurement = unit
            self._attr_device_class = SensorDeviceClass.DATA_SIZE
            self._attr_suggested_display_precision = 2
            self._attr_suggested_unit_of_measurement = UnitOfInformation.GIGABYTES

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("net_stats", {}).get(self._name, {}).get(self._key)


class DiskSensor(IStoreOSEntity, SensorEntity):
    data_group = GROUP_STORAGE

    def __init__(self, coordinator, mount, key, label, label_en, unit, icon, dev) -> None:
        self._mount = mount
        self._key = key
        mlabel = "系统盘" if mount == "/" else mount
        mlabel_en = "System disk" if mount == "/" else mount
        super().__init__(coordinator, f"disk_{mount}_{key}", dev)
        self._attr_name = pick(
            self.coordinator.hass, f"{mlabel} {label}", f"{mlabel_en} {label_en}"
        )
        self._attr_icon = icon
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self):
        for disk in (self.coordinator.data or {}).get("disks") or []:
            if disk["mount"] == self._mount:
                return disk.get(self._key)
        return None


class RadioChannelSensor(IStoreOSEntity, SensorEntity):
    """无线接口信道传感器（其余运行状态放属性）。

    仅在有无线硬件（iwinfo 能列出设备）时创建。
    """

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:router-wireless"
    # 属性名的中英翻译挂在 entity.sensor.radio_channel 下
    _attr_translation_key = "radio_channel"
    data_group = GROUP_INTERFACES

    def __init__(self, coordinator, dev: str, dev_obj) -> None:
        super().__init__(coordinator, f"radio_{dev}_channel", dev_obj)
        self._dev = dev
        self._attr_name = pick(
            self.coordinator.hass, f"{dev} 信道", f"{dev} channel"
        )

    @property
    def _radio(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("wifi_radios", {}).get(self._dev, {})

    @property
    def native_value(self):
        return self._radio.get("channel")

    @property
    def available(self) -> bool:
        # 无线被关掉或硬件没了，iwinfo 列不出这个 radio：显示不可用而不是空值
        return super().available and bool(self._radio)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        r = self._radio
        attrs: dict[str, Any] = {}
        for key in ("ssid", "frequency", "tx_power", "signal", "bitrate", "encryption", "hw_modes"):
            if r.get(key) is not None:
                attrs[key] = r[key]
        return attrs
