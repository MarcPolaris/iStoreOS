"""iStoreOS Router 开关：服务启停（按配置界面勾选）+ 主路由 WiFi 开关。"""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import IStoreOSError
from .const import GROUP_CLIENTS, GROUP_SERVICES, service_label
from .coordinator import IStoreOSCoordinator
from .entity import IStoreOSEntity, pick, services_device, system_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    entities: list[SwitchEntity] = []

    # 只出配置界面勾选的服务（已与路由器上实际存在取交集）；服务组被关则整组不出
    added: set[str] = set()

    def new_entities(dev_svc) -> list[SwitchEntity]:
        new: list[SwitchEntity] = []
        for name in coordinator.enabled_services:
            if name in added:
                continue
            added.add(name)
            new.append(ServiceSwitch(coordinator, name, dev_svc))
        return new

    if coordinator.group_enabled(GROUP_SERVICES):
        entities.extend(new_entities(services_device(coordinator)))

    # 主路由才有无线（挂在系统概览上，终端组关闭则不出：它的状态随终端组采集）
    if coordinator.is_main and coordinator.group_enabled(GROUP_CLIENTS):
        entities.append(WifiSwitch(coordinator, system_device(coordinator)))

    async_add_entities(entities)

    @callback
    def _sync() -> None:
        # 服务是运行中装上的：刷新后补建。读不到时数据是旧的，不据此补建
        if not coordinator.group_enabled(GROUP_SERVICES):
            return
        errors = (coordinator.data or {}).get("errors") or {}
        if GROUP_SERVICES in errors:
            return
        new = new_entities(services_device(coordinator))
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(_sync))


class ServiceSwitch(IStoreOSEntity, SwitchEntity):
    """服务启停开关（开=运行中）。"""

    _attr_icon = "mdi:power"
    data_group = GROUP_SERVICES

    def __init__(self, coordinator, name, dev) -> None:
        # unique_id 用配置里的写法（保住已有实体）；调用路由器时换成真实服务名
        super().__init__(coordinator, f"svc_{name}", dev)
        self._name = name
        self._attr_name = pick(
            self.coordinator.hass,
            service_label(name),
            service_label(name, english=True),
        )

    @property
    def _real(self) -> str:
        return self.coordinator.service_real_name(self._name)

    @property
    def is_on(self) -> bool | None:
        return (self.coordinator.data or {}).get("services", {}).get(self._real, {}).get(
            "running", False
        )

    async def async_turn_on(self, **kwargs) -> None:
        await self._manage("start")

    async def async_turn_off(self, **kwargs) -> None:
        await self._manage("stop")

    async def _manage(self, action: str) -> None:
        try:
            await self.coordinator.api.manage_service(self._real, action)
        except IStoreOSError as err:
            raise HomeAssistantError(
                f"服务 {self._real} {action} 失败: {err}"
            ) from err
        # 状态以路由器实际为准：让系统档立刻重新采集，不等轮询间隔
        self.coordinator.invalidate_tier("system")
        await self.coordinator.async_request_refresh()


class WifiSwitch(IStoreOSEntity, SwitchEntity):
    """主路由无线总开关。

    状态读路由器的实际配置（各 radio 是否 disabled），不在本地记账。
    """

    _attr_icon = "mdi:wifi"
    data_group = GROUP_CLIENTS

    def __init__(self, coordinator, dev) -> None:
        super().__init__(coordinator, "wifi_enable", dev)
        self._attr_name = pick(coordinator.hass, "WiFi 无线", "WiFi radio")

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get("wifi_enabled")

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        try:
            await self.coordinator.api.set_wifi(enabled)
        except IStoreOSError as err:
            raise HomeAssistantError(f"开关无线失败: {err}") from err
        self.coordinator.invalidate_tier("clients")
        await self.coordinator.async_request_refresh()
