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

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NET_STAT_KEYS
from .coordinator import IStoreOSCoordinator


def is_zh(hass) -> bool:
    """界面语言是否中文（zh、zh-Hans、zh-CN 都算）。"""
    lang = getattr(getattr(hass, "config", None), "language", None) or "zh-Hans"
    return str(lang).lower().startswith("zh")


def pick(hass, zh: str, en: str) -> str:
    """按界面语言二选一。"""
    return zh if is_zh(hass) else en


def interface_uids(data: dict[str, Any]) -> set[str]:
    """当前数据下应当存在的接口类实体 unique_id 后缀（不含 DOMAIN_<标识>_ 前缀）。

    sensor / binary_sensor 用它补建新出现的网口，__init__ 用它清理已消失的。
    """
    uids: set[str] = set()
    for name, meta in (data.get("interfaces") or {}).items():
        uids.add(f"if_{name}_up")
        if meta.get("ipv4"):
            uids.add(f"if_{name}_ip")
    for name in (data.get("network_devices") or {}):
        uids.add(f"if_{name}_speed")
        uids.update(f"if_{name}_{key}" for key in NET_STAT_KEYS)
    for dev in (data.get("wifi_radios") or {}):
        uids.add(f"radio_{dev}_channel")
    return uids


class IStoreOSEntity(CoordinatorEntity[IStoreOSCoordinator]):
    """所有实体的公共基类。"""

    _attr_has_entity_name = True
    # 实体的数据来自哪个分组；该组采集失败时实体不可用，而不是显示上一轮的旧值
    data_group: str | None = None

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

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if not self.data_group:
            return True
        # 该组被关掉后不再采集，留着的是旧数据：显示不可用
        if not self.coordinator.group_enabled(self.data_group):
            return False
        errors = (self.coordinator.data or {}).get("errors")
        return not (errors and self.data_group in errors)


# 子设备：分组 key -> (中文名, 英文名, 型号)。入口建设备和实体挂设备都用这一份
SUB_DEVICES: dict[str, tuple[str, str, str]] = {
    "interfaces": ("网络接口", "Interfaces", "Interface Monitor"),
    "storage": ("存储", "Storage", "Storage Monitor"),
    "services": ("服务", "Services", "Services"),
    "clients": ("终端监控", "LAN clients", "LAN clients"),
}

MANUFACTURER = "iStoreOS"


def sub_device_id(coordinator: IStoreOSCoordinator, key: str) -> tuple[str, str]:
    """子设备的注册表标识，用稳定标识 mac+分组。"""
    return (DOMAIN, f"{coordinator.mac}_{key}")


def _sub_device(coordinator: IStoreOSCoordinator, key: str) -> DeviceInfo:
    """子设备通用构造：identifiers 用稳定标识 mac+分组，via_device_id 挂主设备。"""
    name, name_en, model = SUB_DEVICES[key]
    return DeviceInfo(
        identifiers={sub_device_id(coordinator, key)},
        name=pick(coordinator.hass, name, name_en),
        manufacturer=MANUFACTURER,
        model=model,
        via_device_id=coordinator.device_id,
    )


def system_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """主设备：系统概览。标识用稳定 MAC，管理页地址跟随条目的地址/端口/SSL。"""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.mac)},
        name=pick(coordinator.hass, "系统概览", "System overview"),
        manufacturer=MANUFACTURER,
        model=coordinator.model,
        hw_version=coordinator.hw_version,
        sw_version=coordinator.sw_version,
        configuration_url=coordinator.configuration_url,
    )


def interfaces_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """网络接口：所有网口的连接/速率/流量实体放同一个设备。"""
    return _sub_device(coordinator, "interfaces")


def storage_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """存储：所有挂载点放同一个设备。"""
    return _sub_device(coordinator, "storage")


def services_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """服务：所有服务开关/重启按钮/重启设备。"""
    return _sub_device(coordinator, "services")


def clients_device(coordinator: IStoreOSCoordinator) -> DeviceInfo:
    """终端监控：接入设备追踪器 + 在线终端数。"""
    return _sub_device(coordinator, "clients")
