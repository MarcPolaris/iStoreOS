"""iStoreOS 传感器：系统 / 网口 / 磁盘 / 连接 / 代理 / 终端。

按子设备分组（iKuai 架构）：
- 系统概览：运行时间、负载 1/5/15m、内存占用/明细、swap、连接跟踪数
- 网络接口：每口 IP、协商速率、收发字节、收发包、错误数
- 存储：每挂载点占用/总量/已用/可用
- 代理：网关延迟、代理插件状态
- 终端监控：在线终端数
- 主路由专属：WAN IP、无线客户端数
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
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SERVICE_LABELS
from .coordinator import IStoreOSCoordinator
from .entity import (
    IStoreOSEntity,
    clients_device,
    interfaces_device,
    proxy_device,
    storage_device,
    system_device,
)


@dataclass(frozen=True, kw_only=True)
class IStoreOSSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]


SYSTEM_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="uptime", name="运行时间", icon="mdi:clock-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement="s",
        value_fn=lambda d: d["system"].get("uptime", 0),
    ),
    IStoreOSSensorDescription(
        key="load_1m", name="1 分钟负载", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_1m", 0),
    ),
    IStoreOSSensorDescription(
        key="load_5m", name="5 分钟负载", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_5m", 0),
    ),
    IStoreOSSensorDescription(
        key="load_15m", name="15 分钟负载", icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("load_15m", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_pct", name="内存占用", icon="mdi:memory",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["system"].get("memory_pct", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_total", name="内存总量", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_total", 0),
    ),
    IStoreOSSensorDescription(
        key="memory_free", name="内存可用", icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement="B",
        suggested_display_precision=2,
        value_fn=lambda d: d["system"].get("memory_available", 0),
    ),
    IStoreOSSensorDescription(
        key="conntrack", name="连接跟踪数", icon="mdi:transmission-tower",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d["conntrack"].get("current", 0),
    ),
    IStoreOSSensorDescription(
        key="conntrack_max", name="连接跟踪上限", icon="mdi:transmission-tower",
        value_fn=lambda d: d["conntrack"].get("max", 0),
    ),
)

PROXY_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="wan_latency", name="网关延迟", icon="mdi:speedometer",
        native_unit_of_measurement="ms", device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("wan_latency"),
    ),
    IStoreOSSensorDescription(
        key="arp_total", name="在线终端数", icon="mdi:account-network",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.get("clients") or {}),
    ),
)

MAIN_ONLY_SENSORS: tuple[IStoreOSSensorDescription, ...] = (
    IStoreOSSensorDescription(
        key="wan_ip", name="WAN 公网 IP", icon="mdi:ip-network",
        value_fn=lambda d: (d.get("wan") or {}).get("ipv4"),
    ),
    IStoreOSSensorDescription(
        key="wifi_clients", name="无线客户端数", icon="mdi:wifi",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.get("wireless", {}) or {}),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    dev_sys = system_device(coordinator)
    dev_if = interfaces_device(coordinator)
    dev_proxy = proxy_device(coordinator)
    dev_clients = clients_device(coordinator)

    for desc in SYSTEM_SENSORS:
        entities.append(IStoreOSSensor(coordinator, desc, dev_sys, "sys"))

    data = coordinator.data or {}
    # 网口：IP / 速率 / 收发字节 / 收发包 / 错误
    for name, meta in (data.get("interfaces") or {}).items():
        if meta.get("ipv4"):
            entities.append(InterfaceIpSensor(coordinator, name, dev_if))
    for name in (data.get("speeds") or {}):
        entities.append(InterfaceSpeedSensor(coordinator, name, dev_if))
    for name, stats in (data.get("net_stats") or {}).items():
        for key, label, unit, icon, increasing in (
            ("rx_bytes", "接收流量", "B", "mdi:download", True),
            ("tx_bytes", "发送流量", "B", "mdi:upload", True),
            ("rx_packets", "接收包", None, "mdi:packet", True),
            ("tx_packets", "发送包", None, "mdi:packet", True),
            ("rx_errors", "接收错误", None, "mdi:alert-circle", True),
            ("tx_errors", "发送错误", None, "mdi:alert-circle", True),
        ):
            entities.append(
                InterfaceStatSensor(coordinator, name, key, label, unit, icon, dev_if, increasing)
            )

    # 磁盘：每挂载点占用/总量/已用/可用
    for disk in data.get("disks") or []:
        dev_disk = storage_device(coordinator, disk["mount"])
        for key, label, unit, icon in (
            ("percent", "占用率", "%", "mdi:harddisk"),
            ("total", "总容量", "MB", "mdi:harddisk"),
            ("used", "已用", "MB", "mdi:harddisk"),
            ("free", "可用", "MB", "mdi:harddisk"),
        ):
            entities.append(DiskSensor(coordinator, disk["mount"], key, label, unit, icon, dev_disk))

    # 代理插件状态
    for name in data.get("proxy") or {}:
        entities.append(ProxySensor(coordinator, name, dev_proxy))

    # 网关延迟 + 在线终端数
    for desc in PROXY_SENSORS:
        dev = dev_clients if desc.key == "arp_total" else dev_proxy
        entities.append(IStoreOSSensor(coordinator, desc, dev, "net"))

    # 主路由专属
    if coordinator.is_main:
        for desc in MAIN_ONLY_SENSORS:
            dev = dev_sys if desc.key == "wan_ip" else dev_clients
            entities.append(IStoreOSSensor(coordinator, desc, dev, "main"))

    async_add_entities(entities)


class IStoreOSSensor(IStoreOSEntity, SensorEntity):
    """通用传感器。"""

    entity_description: IStoreOSSensorDescription

    def __init__(self, coordinator, desc, dev, prefix="sys") -> None:
        # 保持 unique_id = key，旧实体自动归位到新子设备，避免残留
        super().__init__(coordinator, desc.key, dev)
        self.entity_description = desc

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)


class InterfaceIpSensor(IStoreOSEntity, SensorEntity):
    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"if_{name}_ip", dev)
        self._name = name
        self._attr_name = f"{name} IP"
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
        self._attr_name = f"{name} 协商速率"

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("speeds", {}).get(self._name)


class InterfaceStatSensor(IStoreOSEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, name, key, label, unit, icon, dev, increasing=True) -> None:
        super().__init__(coordinator, f"if_{name}_{key}", dev)
        self._name = name
        self._key = key
        self._attr_name = f"{name} {label}"
        self._attr_icon = icon
        self._attr_state_class = (
            SensorStateClass.TOTAL_INCREASING if increasing else SensorStateClass.MEASUREMENT
        )
        if unit:
            self._attr_native_unit_of_measurement = unit
            self._attr_device_class = SensorDeviceClass.DATA_SIZE
            self._attr_suggested_display_precision = 2

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("net_stats", {}).get(self._name, {}).get(self._key)


class DiskSensor(IStoreOSEntity, SensorEntity):
    def __init__(self, coordinator, mount, key, label, unit, icon, dev) -> None:
        self._mount = mount
        self._key = key
        mlabel = "系统盘" if mount == "/" else mount
        super().__init__(coordinator, f"disk_{mount}_{key}", dev)
        self._attr_name = f"{mlabel} {label}"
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


class ProxySensor(IStoreOSEntity, SensorEntity):
    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"proxy_{name}", dev)
        self._name = name
        label = SERVICE_LABELS.get(name.lower(), name)
        self._attr_name = f"{label} 状态"
        self._attr_icon = "mdi:shield-check"

    @property
    def native_value(self):
        running = (self.coordinator.data or {}).get("proxy", {}).get(self._name)
        return "运行中" if running else "已停止"
