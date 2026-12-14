"""实体基类与设备信息（子设备分组架构）。

一个集成分成多个子设备，前端按「中枢」分组展示：
- 系统概览（主设备 / hub）
- 网络接口 Interface Monitor（所有网口实体放一组）
- 存储 Storage（所有挂载点放一起）
- 服务 Services（用户勾选的服务开关/重启按钮 + 重启设备）
- 终端监控 LAN clients
所有子设备通过 via_device_id 挂到主设备。
"""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import IStoreOSCoordinator


def is_zh(hass) -> bool:
    """界面语言是否中文（zh、zh-Hans、zh-CN 都算）。"""
    lang = getattr(getattr(hass, "config", None), "language", None) or "zh-Hans"
    return str(lang).lower().startswith("zh")


def pick(hass, zh: str, en: str) -> str:
    """按界面语言二选一。"""
    return zh if is_zh(hass) else en


class IStoreOSEntity(CoordinatorEntity[IStoreOSCoordinator]):
    """所有实体的公共基类。"""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: IStoreOSCoordinator,
        unique_key: str,
        device_info: DeviceInfo | None = None,
    ) -> None:
        super().__init__(coordinator)
        # 用稳定标识（MAC）而非 IP 拼 unique_id：IP 换了不会整批重挂
        self._attr_unique_id = f"{DOMAIN}_{coordinator.mac}_{unique_key}"
        self._attr_device_info = device_info or system_device(coordinator)


def _base(coordinator: IStoreOSCoordinator, suffix: str, name: str, name_en: str, model: str) -> DeviceInfo:
    """子设备通用构造：identifiers 用稳定标识 mac+suffix，via_device_id 挂主设备。"""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.mac}_{suffix}")},
        name=pick(coordinator.hass, name, name_en),
        manufacturer="iStoreOS",
        model=model,
        via_device_id=coordinator.device_id,
    )


def system_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """主设备：系统概览。标识用稳定 MAC，配置页仍指向当前 IP。"""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.mac)},
        name=pick(coordinator.hass, "系统概览", "System overview"),
        manufacturer="iStoreOS",
        model=coordinator.model,
        sw_version=coordinator.sw_version,
        configuration_url=f"http://{coordinator.host}",
    )


def interfaces_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """网络接口：所有网口的连接/速率/流量实体放同一个设备。"""
    return _base(coordinator, "interfaces", "网络接口", "Interfaces", "Interface Monitor")


def storage_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """存储：所有挂载点放同一个设备。"""
    return _base(coordinator, "storage", "存储", "Storage", "Storage Monitor")


def services_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """服务：所有服务开关/重启按钮/代理状态/重启设备。"""
    return _base(coordinator, "services", "服务", "Services", "Services")


def clients_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """终端监控：接入设备追踪器 + 在线终端数。"""
    return _base(coordinator, "clients", "终端监控", "LAN clients", "LAN clients")
