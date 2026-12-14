"""iStoreOS 接入设备追踪（LAN 客户端）。

数据源：ARP 表（/proc/net/arp，经 ubus file.exec 读取）。
- 默认自动追踪所有 LAN 客户端（CONF_TRACK_ALL）
- 也可只追踪指定 MAC（CONF_TRACKERS，{mac: {name}}）
- 离线宽限期 CONF_OFFLINE_GRACE 分钟，避免 Wi-Fi 漫游抖动误判
- 追踪器归入"终端监控"子设备
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity, SourceType
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, GROUP_CLIENTS, LOGGER
from .coordinator import IStoreOSCoordinator, normalize_mac
from .entity import IStoreOSEntity, clients_device


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _sync() -> None:
        # 协调器已按 CONF_TRACK_ALL / CONF_TRACKERS 过滤出应追踪的客户端；
        # 终端监控组被关闭时不新增，仅清理旧实体
        clients_enabled = coordinator.group_enabled(GROUP_CLIENTS)
        current = coordinator.data.get("clients", {}) if coordinator.data else {}
        if not clients_enabled:
            current = {}
        wanted_macs = set(current)

        if clients_enabled:
            new_entities = []
            for mac, client in current.items():
                uid = f"track_{mac}"
                if uid in added:
                    continue
                new_entities.append(
                    IStoreOSTracker(coordinator, mac, client.get("name"), uid)
                )
                added.add(uid)
            if new_entities:
                async_add_entities(new_entities, True)

        # 移除不再需要追踪的实体（配置改名单/过滤策略变化后）
        # 兼容两种历史 unique_id：v1.0 裸 MAC、v1.1+ 的 DOMAIN_<标识>_track_ 前缀
        registry = er.async_get(hass)
        prefix = f"{DOMAIN}_{coordinator.mac}_track_"
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if not entity.entity_id.startswith("device_tracker."):
                continue
            uid = entity.unique_id
            candidate = uid[len(prefix):] if uid.startswith(prefix) else uid
            if normalize_mac(candidate) not in wanted_macs:
                LOGGER.debug("移除已取消追踪的终端 %s", entity.entity_id)
                registry.async_remove(entity.entity_id)
                added.discard(uid)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class IStoreOSTracker(IStoreOSEntity, ScannerEntity):
    """LAN 终端在线追踪（路由器 ARP 来源）。"""

    _attr_has_entity_name = False
    _attr_source_type = SourceType.ROUTER
    _attr_entity_registry_enabled_default = True

    def __init__(
        self, coordinator: IStoreOSCoordinator, mac: str, name: str | None, uid: str
    ) -> None:
        # 基类 unique_id = f"{DOMAIN}_{mac}_{uid}"（标识用稳定 MAC，非 IP）
        super().__init__(coordinator, uid, clients_device(coordinator))
        self._mac = mac
        self._custom_name = name

    @property
    def _client(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("clients", {}).get(self._mac, {})

    @property
    def name(self) -> str | None:
        return self._custom_name or self._client.get("name") or self._mac

    @property
    def is_connected(self) -> bool:
        return bool(self._client) and not self._client.get("offline_buffering", False)

    @property
    def mac_address(self) -> str | None:
        return self._mac

    @property
    def ip_address(self) -> str | None:
        return self._client.get("ip")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        client = self._client
        attrs: dict[str, Any] = {
            "mac": self._mac,
            "ip": client.get("ip"),
            "interface": client.get("interface"),
            "buffered": client.get("offline_buffering", False),
        }
        # 无线终端附加信息（有 iwinfo assoclist 数据才出现）
        for key, label in (
            ("rssi", "信号强度_dBm"),
            ("rx_rate", "接收速率_Mbps"),
            ("tx_rate", "发送速率_Mbps"),
            ("band", "频段"),
            ("connected_time", "已连接秒数"),
        ):
            value = client.get(key)
            if value is not None:
                attrs[label] = value
        return attrs
