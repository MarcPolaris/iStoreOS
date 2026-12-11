"""iStoreOS Router 按钮：重启路由器 + 每个勾选服务的重启按钮。"""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import GROUP_SERVICES, GROUP_SYSTEM, service_label
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, pick, services_device, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    entities: list[ButtonEntity] = []
    if coordinator.group_enabled(GROUP_SYSTEM):
        entities.append(RebootButton(coordinator, system_device(coordinator)))
    if coordinator.group_enabled(GROUP_SERVICES):
        dev_svc = services_device(coordinator)
        for name in coordinator.enabled_services:
            entities.append(RestartServiceButton(coordinator, name, dev_svc))
    async_add_entities(entities)


class RebootButton(IStoreOSEntity, ButtonEntity):
    """重启路由器。"""

    _attr_name = "重启设备"
    _attr_icon = "mdi:restart"

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "reboot", dev)
        self._attr_name = pick(coordinator.hass, "重启设备", "Reboot device")

    async def async_press(self) -> None:
        await self.coordinator.api.call("system", "reboot")


class RestartServiceButton(IStoreOSEntity, ButtonEntity):
    """重启单个服务。"""

    _attr_icon = "mdi:restart"

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"restart_{name}", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass,
            f"重启 {service_label(name)}",
            f"Restart {service_label(name, english=True)}",
        )

    async def async_press(self) -> None:
        await self.coordinator.api.manage_service(self._name, "restart")
        await self.coordinator.async_request_refresh()
