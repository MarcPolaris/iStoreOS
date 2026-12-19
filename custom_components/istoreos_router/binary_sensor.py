"""iStoreOS 二进制传感器：网口连接 / WAN 在线。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import GROUP_INTERFACES
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, interfaces_device, pick, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    added: set[str] = set()  # 本次装载期间已经交给 HA 的逻辑接口名

    def new_entities(dev_if) -> list[BinarySensorEntity]:
        """当前数据里有、还没建过实体的网口（回环等已被协调器滤掉）。"""
        new: list[BinarySensorEntity] = []
        for name in (coordinator.data or {}).get("interfaces") or {}:
            if name in added:
                continue
            added.add(name)
            new.append(InterfaceUpBinarySensor(coordinator, name, dev_if))
        return new

    if coordinator.group_enabled(GROUP_INTERFACES):
        entities: list[BinarySensorEntity] = new_entities(interfaces_device(coordinator))
        # 主路由：WAN 口在线。路由器上有 WAN 逻辑接口就建，断网时显示「关」，
        # 而不是只在拿到公网 IP 时才有实体
        if coordinator.is_main and (coordinator.data or {}).get("wan"):
            entities.append(WanOnlineBinarySensor(coordinator, system_device(coordinator)))
    else:
        entities = []
    async_add_entities(entities)

    @callback
    def _sync() -> None:
        # 接口组读不到时数据是旧的，不据此补建
        if not coordinator.group_enabled(GROUP_INTERFACES):
            return
        errors = (coordinator.data or {}).get("errors") or {}
        if GROUP_INTERFACES in errors:
            return
        new = new_entities(interfaces_device(coordinator))
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(_sync))


class InterfaceUpBinarySensor(IStoreOSEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    data_group = GROUP_INTERFACES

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
    """WAN 逻辑接口是否 up（断线 / 拨号失败时为关）。"""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    # WAN 状态随接口组采集（network.interface dump）
    data_group = GROUP_INTERFACES

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "wan_online", dev)
        self._attr_name = pick(coordinator.hass, "WAN 在线", "WAN online")

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("wan", {}).get("up"))
