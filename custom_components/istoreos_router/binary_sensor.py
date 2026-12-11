"""iStoreOS 二进制传感器：网口连接 / 载波 / WAN 在线。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import GROUP_INTERFACES, GROUP_SYSTEM
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, interfaces_device, pick, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    data = coordinator.data or {}
    entities = []

    if coordinator.group_enabled(GROUP_INTERFACES):
        dev_if = interfaces_device(coordinator)
        for name, meta in (data.get("interfaces") or {}).items():
            entities.append(InterfaceUpBinarySensor(coordinator, name, dev_if))

    # 主路由：WAN 口在线（挂系统概览）
    if (
        coordinator.is_main
        and coordinator.group_enabled(GROUP_SYSTEM)
        and (data.get("wan") or {}).get("ipv4")
    ):
        entities.append(WanOnlineBinarySensor(coordinator, system_device(coordinator)))

    async_add_entities(entities)


class InterfaceUpBinarySensor(IStoreOSEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"if_{name}_up", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass, f"{name} 连接", f"{name} link"
        )

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("interfaces", {}).get(self._name, {}).get("up", False))


class WanOnlineBinarySensor(IStoreOSEntity, BinarySensorEntity):
    _attr_name = "WAN 在线"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "wan_online", dev)
        self._attr_name = pick(coordinator.hass, "WAN 在线", "WAN online")

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("wan"))
