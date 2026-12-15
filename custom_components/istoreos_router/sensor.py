"""iStoreOS 传感器：系统 / 网口 / 磁盘 / 连接 / 终端。

按子设备分组：
- 系统概览（主设备）：运行时长、CPU 使用率、负载、内存明细、swap、连接数、
  主机名、内核版本、主板型号、固件、网关延迟；主路由另加 WAN IP
- 网络接口（一个设备）：各网口 IP、协商速率、收发字节、收发包、错误数
- 存储（一个设备）：各挂载点占用/总量/已用/可用
- 终端监控：在线终端数（走旁路由的设备）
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
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    GROUP_CLIENTS,
    GROUP_INTERFACES,
    GROUP_STORAGE,
    GROUP_SYSTEM,
)
from .coordinator import IStoreOSCoordinator
from .entity import (
    IStoreOSEntity,
    pick,
    clients_device,
    interfaces_device,
    storage_device,
    system_device,
)


@dataclass(frozen=True, kw_only=True)
class IStoreOSSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]
    name_en: str | None = None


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
        value_fn=lambda d: d["conntrack"].get("current", 0),
    ),
    IStoreOSSensorDescription(
        key="conntrack_max", name="连接跟踪上限", name_en="Conntrack limit", icon="mdi:transmission-tower",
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
    IStoreOSSensorDescription(
        key="wan_ip", name="WAN 公网 IP", name_en="WAN public IP", icon="mdi:ip-network",
        value_fn=lambda d: (d.get("wan") or {}).get("ipv4"),
    ),
    IStoreOSSensorDescription(
        key="wifi_clients", name="无线客户端数", name_en="Wireless clients", icon="mdi:wifi",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.get("wireless", {}) or {}),
    ),
)

CLIENTS_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="arp_total", name="在线终端数", name_en="Online clients", icon="mdi:account-network",
        state_class=SensorStateClass.MEASUREMENT,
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


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    dev_sys = system_device(coordinator)
    dev_disk = storage_device(coordinator)
    dev_clients = clients_device(coordinator)
    hide_unavailable = coordinator.hide_unavailable

    if coordinator.group_enabled(GROUP_SYSTEM):
        for desc in SYSTEM_SENSORS:
            entities.append(IStoreOSSensor(coordinator, desc, dev_sys))

    data = coordinator.data or {}
    # 网口：全部归一个「网络接口」设备，IP / 速率 / 收发字节 / 收发包 / 错误
    if coordinator.group_enabled(GROUP_INTERFACES):
        dev_if = interfaces_device(coordinator)
        for name, meta in (data.get("interfaces") or {}).items():
            if meta.get("ipv4"):
                entities.append(InterfaceIpSensor(coordinator, name, dev_if))
        for name in (data.get("speeds") or {}):
            entities.append(InterfaceSpeedSensor(coordinator, name, dev_if))
        for name, stats in (data.get("net_stats") or {}).items():
            if not stats:
                continue
            for key, label, label_en, unit, icon in (
                ("rx_bytes", "接收流量", "RX traffic", "B", "mdi:download"),
                ("tx_bytes", "发送流量", "TX traffic", "B", "mdi:upload"),
                ("rx_packets", "接收包", "RX packets", None, "mdi:download-network-outline"),
                ("tx_packets", "发送包", "TX packets", None, "mdi:upload-network-outline"),
                ("rx_errors", "接收错误", "RX errors", None, "mdi:alert-circle"),
                ("tx_errors", "发送错误", "TX errors", None, "mdi:alert-circle"),
            ):
                entities.append(
                    InterfaceStatSensor(coordinator, name, key, label, label_en, unit, icon, dev_if)
                )

        # 无线接口运行状态：每 radio 一个「信道」传感器，其余状态进属性。
        # 无线硬件存在才建；hide_unavailable=False 时也无法凭空枚举 radio 名。
        for dev, info in (data.get("wifi_radios") or {}).items():
            entities.append(RadioChannelSensor(coordinator, dev, info, dev_if))

    # 磁盘：所有挂载点放同一个存储设备
    if coordinator.group_enabled(GROUP_STORAGE):
        for disk in data.get("disks") or []:
            for key, label, label_en, unit, icon in (
                ("percent", "占用率", "usage", "%", "mdi:harddisk"),
                ("total", "总容量", "total", "MB", "mdi:harddisk"),
                ("used", "已用", "used", "MB", "mdi:harddisk"),
                ("free", "可用", "available", "MB", "mdi:harddisk"),
            ):
                entities.append(DiskSensor(coordinator, disk["mount"], key, label, label_en, unit, icon, dev_disk))

    if coordinator.group_enabled(GROUP_CLIENTS):
        # 终端监控：在线终端数
        for desc in CLIENTS_SENSORS:
            entities.append(IStoreOSSensor(coordinator, desc, dev_clients))

    # CPU 温度：默认「读不到就隐藏」（VM 自动消失）；
    # 用户在选项里关掉「隐藏不可用传感器」时强制创建，显示 unavailable，
    # 以后换了有温度传感器的硬件会自动出值。
    if coordinator.group_enabled(GROUP_SYSTEM):
        cpu_temp_val = (data.get("system") or {}).get("cpu_temp")
        if not hide_unavailable or cpu_temp_val is not None:
            entities.append(IStoreOSSensor(coordinator, CPU_TEMP_SENSOR, dev_sys))

    # 主路由专属
    if coordinator.is_main and coordinator.group_enabled(GROUP_SYSTEM):
        for desc in MAIN_ONLY_SENSORS:
            dev = dev_sys if desc.key == "wan_ip" else dev_clients
            entities.append(IStoreOSSensor(coordinator, desc, dev))

    async_add_entities(entities)


class IStoreOSSensor(IStoreOSEntity, SensorEntity):
    """通用传感器。"""

    entity_description: IStoreOSSensorDescription

    def __init__(self, coordinator, desc, dev) -> None:
        # 保持 unique_id = key，旧实体自动归位到新子设备，避免残留
        super().__init__(coordinator, desc.key, dev)
        self.entity_description = desc
        if desc.name_en:
            self._attr_name = pick(coordinator.hass, desc.name, desc.name_en)

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)


class InterfaceIpSensor(IStoreOSEntity, SensorEntity):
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
        if unit == "%":
            self._attr_native_unit_of_measurement = "%"
        elif unit:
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

    def __init__(self, coordinator, dev: str, info: dict[str, Any], dev_obj) -> None:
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
    def extra_state_attributes(self) -> dict[str, Any]:
        r = self._radio
        attrs: dict[str, Any] = {}
        if r.get("ssid"):
            attrs["ssid"] = r["ssid"]
        if r.get("frequency"):
            attrs["频率_MHz"] = r["frequency"]
        if r.get("tx_power") is not None:
            attrs["发射功率_dBm"] = r["tx_power"]
        if r.get("signal") is not None:
            attrs["信号_dBm"] = r["signal"]
        if r.get("bitrate") is not None:
            attrs["速率_Mbps"] = r["bitrate"]
        if r.get("encryption"):
            attrs["加密"] = r["encryption"]
        if r.get("hw_modes"):
            attrs["支持模式"] = r["hw_modes"]
        return attrs
