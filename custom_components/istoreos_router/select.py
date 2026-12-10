"""iStoreOS Router：运行模式选择（主路由 / 旁路由）。"""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_ROUTER_MODE,
    DOMAIN,
    ROUTER_MODE_BY_LABEL,
    ROUTER_MODE_LABELS,
    ROUTER_MODES,
)
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    async_add_entities([RouterModeSelect(coordinator, entry)])


class RouterModeSelect(IStoreOSEntity, SelectEntity):
    """切换主路由 / 旁路由模式。

    旁路由：无 WAN / 无无线，展示 LAN、IPTV、代理、磁盘、连接数等。
    主路由：额外展示 WAN 状态 / 公网 IP / 无线客户端 / WiFi 开关。
    切换后重载集成，平台按新模式重建实体。
    """

    _attr_translation_key = "router_mode"
    _attr_icon = "mdi:router-network"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: IStoreOSCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, "router_mode", system_device(coordinator))
        self._entry = entry
        self._attr_options = list(ROUTER_MODE_LABELS)

    @property
    def current_option(self) -> str | None:
        mode = self.coordinator.data.get("mode") if self.coordinator.data else None
        return ROUTER_MODES.get(mode)

    async def async_select_option(self, option: str) -> None:
        mode = ROUTER_MODE_BY_LABEL.get(option)
        if not mode or mode == self.coordinator.mode:
            return
        # 写 options -> update listener 触发 reload
        new_options = dict(self._entry.options)
        new_options[CONF_ROUTER_MODE] = mode
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
