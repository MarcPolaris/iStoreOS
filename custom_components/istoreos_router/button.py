"""iStoreOS Router 按钮：重启路由器 / 重启网络。"""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    async_add_entities(
        [RebootButton(coordinator, system_device(coordinator))]
    )


class RebootButton(IStoreOSEntity, ButtonEntity):
    """重启路由器。"""

    _attr_name = "重启路由器"
    _attr_icon = "mdi:restart"

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "reboot", dev)

    async def async_press(self) -> None:
        await self.coordinator.api.call("system", "reboot")
