"""iStoreOS 二进制传感器：网口连接 / 载波 / WAN 在线。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, interfaces_device, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    data = coordinator.data or {}
    entities = []
    dev_if = interfaces_device(coordinator)

    for name, meta in (data.get("interfaces") or {}).items():
        entities.append(InterfaceUpBinarySensor(coordinator, name, dev_if))

    # 主路由：WAN 口在线
    if coordinator.is_main and (data.get("wan") or {}).get("ipv4"):
        entities.append(WanOnlineBinarySensor(coordinator, system_device(coordinator)))

    async_add_entities(entities)


class InterfaceUpBinarySensor(IStoreOSEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"if_{name}_up", dev)
        self._name = name
        self._attr_name = f"{name} 连接"

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("interfaces", {}).get(self._name, {}).get("up", False))


class WanOnlineBinarySensor(IStoreOSEntity, BinarySensorEntity):
    _attr_name = "WAN 在线"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "wan_online", dev)

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("wan"))
