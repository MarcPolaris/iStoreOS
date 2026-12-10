"""实体基类与设备信息（iKuai 式子设备分组架构）。

一个集成分成多个逻辑子设备，前端像 iKuai 那样按「中枢」分组展示：
- 系统概览（主设备 / hub）
- 网络接口 Interface Monitor
- 存储 Storage
- 系统管理 Maintenance
- 终端监控 LAN clients
- 代理 Proxy
所有子设备通过 via_device_id 挂到主设备。
"""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import IStoreOSCoordinator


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
        self._attr_unique_id = f"{DOMAIN}_{coordinator.host}_{unique_key}"
        self._attr_device_info = device_info or system_device(coordinator)


def _base(coordinator: IStoreOSCoordinator, suffix: str, name: str, model: str) -> DeviceInfo:
    """子设备通用构造：identifiers 用 host+suffix，via_device 挂主设备。"""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.host}_{suffix}")},
        name=name,
        manufacturer="iStoreOS",
        model=model,
        via_device_id=coordinator.device_id,
    )


def system_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """主设备：系统概览。"""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.host)},
        name="系统概览",
        manufacturer="iStoreOS",
        model=coordinator.model,
        sw_version=coordinator.sw_version,
        configuration_url=f"http://{coordinator.host}",
    )


def interfaces_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    return _base(coordinator, "interfaces", "网络接口", "Interface Monitor")


def storage_device(coordinator: IStoreOSCoordinator, mount: str | None = None) -> DeviceInfo:
    """存储：整体一个设备；挂载点多了再按需拆。"""
    if mount:
        label = "系统盘" if mount == "/" else mount
        return _base(coordinator, f"disk_{mount}", f"存储 {label}", "Disk Monitor")
    return _base(coordinator, "storage", "存储", "Storage Monitor")


def maintenance_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    return _base(coordinator, "maintenance", "系统管理", "Maintenance")


def clients_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """终端监控：在线终端数 + 设备追踪器，数据源都是 ARP 表。"""
    return _base(coordinator, "clients", "终端监控", "LAN / Wi-Fi clients")


def proxy_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    return _base(coordinator, "proxy", "代理", "Proxy Monitor")
