"""iStoreOS Router 开关：服务启停（按配置界面勾选）+ 主路由 WiFi 开关。"""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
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
    entities: list[SwitchEntity] = []
    dev_svc = services_device(coordinator)

    # 只出配置界面勾选的服务（已与路由器上实际存在取交集）；服务组被关则整组不出
    if coordinator.group_enabled(GROUP_SERVICES):
        for name in coordinator.enabled_services:
            entities.append(ServiceSwitch(coordinator, name, dev_svc))

    # 主路由才有无线（挂在系统概览上，系统组关闭则不出）
    if coordinator.is_main and coordinator.group_enabled(GROUP_SYSTEM):
        entities.append(WifiSwitch(coordinator, system_device(coordinator)))

    async_add_entities(entities)


class ServiceSwitch(IStoreOSEntity, SwitchEntity):
    """服务启停开关（开=运行中）。"""

    _attr_icon = "mdi:power"

    def __init__(self, coordinator, name, dev) -> None:
        super().__init__(coordinator, f"svc_{name}", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass,
            service_label(name),
            service_label(name, english=True),
        )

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
        self._attr_name = pick(coordinator.hass, "WiFi 无线", "WiFi radio")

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
