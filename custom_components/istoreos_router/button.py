"""iStoreOS Router 按钮：重启路由器 + 每个勾选服务的重启按钮。"""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import IStoreOSError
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

    added: set[str] = set()

    def new_entities() -> list[ButtonEntity]:
        new: list[ButtonEntity] = []
        dev_svc = services_device(coordinator)
        for name in coordinator.enabled_services:
            if name in added:
                continue
            added.add(name)
            new.append(RestartServiceButton(coordinator, name, dev_svc))
        return new

    if coordinator.group_enabled(GROUP_SERVICES):
        entities.extend(new_entities())
    async_add_entities(entities)

    @callback
    def _sync() -> None:
        # 服务是运行中装上的：刷新后补建。读不到时数据是旧的，不据此补建
        if not coordinator.group_enabled(GROUP_SERVICES):
            return
        errors = (coordinator.data or {}).get("errors") or {}
        if GROUP_SERVICES in errors:
            return
        new = new_entities()
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(_sync))


class RebootButton(IStoreOSEntity, ButtonEntity):
    """重启路由器。"""

    _attr_icon = "mdi:restart"

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "reboot", dev)
        self._attr_name = pick(coordinator.hass, "重启设备", "Reboot device")

    async def async_press(self) -> None:
        try:
            await self.coordinator.api.call("system", "reboot")
        except IStoreOSError as err:
            raise HomeAssistantError(f"重启设备失败: {err}") from err


class RestartServiceButton(IStoreOSEntity, ButtonEntity):
    """重启单个服务。"""

    _attr_icon = "mdi:restart"
    data_group = GROUP_SERVICES

    def __init__(self, coordinator, name, dev) -> None:
        # unique_id 用配置里的写法（保住已有实体）；调用路由器时换成真实服务名
        super().__init__(coordinator, f"restart_{name}", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass,
            f"重启 {service_label(name)}",
            f"Restart {service_label(name, english=True)}",
        )

    async def async_press(self) -> None:
        real = self.coordinator.service_real_name(self._name)
        try:
            await self.coordinator.api.manage_service(real, "restart")
        except IStoreOSError as err:
            raise HomeAssistantError(f"重启服务 {real} 失败: {err}") from err
        # 状态以路由器实际为准：让系统档立刻重新采集，不等轮询间隔
        self.coordinator.invalidate_tier("system")
        await self.coordinator.async_request_refresh()
