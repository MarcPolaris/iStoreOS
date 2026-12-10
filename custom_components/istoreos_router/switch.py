"""iStoreOS Router 开关：服务启停 + 主路由 WiFi 开关。"""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SERVICE_LABELS
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, maintenance_device, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    data = coordinator.data or {}
    entities: list[SwitchEntity] = []
    dev_maint = maintenance_device(coordinator)

    for name in (data.get("services") or {}):
        entities.append(ServiceSwitch(coordinator, name, dev_maint))

    # 主路由才有无线
    if coordinator.is_main:
        entities.append(WifiSwitch(coordinator, system_device(coordinator)))

    async_add_entities(entities)


class ServiceSwitch(IStoreOSEntity, SwitchEntity):
    """服务启停开关。"""

    _attr_icon = "mdi:power"

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"svc_{name}", dev)
        self._name = name
        self._attr_name = f"{SERVICE_LABELS.get(name.lower(), name)} 服务"

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data or {}
        return (data.get("services") or {}).get(self._name, {}).get("running", False)

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.api.manage_service(self._name, "start")
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.api.manage_service(self._name, "stop")
        await self.coordinator.async_request_refresh()


class WifiSwitch(IStoreOSEntity, SwitchEntity):
    """主路由无线总开关。"""

    _attr_name = "WiFi 无线"
    _attr_icon = "mdi:wifi"

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "wifi_enable", dev)
        self._state = True

    @property
    def is_on(self) -> bool:
        return self._state

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.api.set_wifi(True)
        self._state = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.api.set_wifi(False)
        self._state = False
        self.async_write_ha_state()
