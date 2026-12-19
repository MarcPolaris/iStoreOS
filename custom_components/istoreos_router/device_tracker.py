"""iStoreOS 接入设备追踪（LAN 客户端）。

数据源：ARP 表（/proc/net/arp，经 ubus file.exec 读取）。
- 默认只追踪真正经本机转发的客户端，可切换为追踪全部 ARP 设备（CONF_TRACK_ALL）
- 也可额外指定始终追踪的 MAC（CONF_TRACKERS，{mac: {name}}）
- 离线宽限期 CONF_OFFLINE_GRACE 分钟，避免 Wi-Fi 漫游抖动误判
- 终端离开后实体保留并显示「离家」，回来再变「在家」：实体、用户改的名字
  和历史曲线都不丢（只有关闭整个「终端监控」分组才删除实体）
- 追踪器归入"终端监控"子设备
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity, SourceType
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, GROUP_CLIENTS
from .coordinator import IStoreOSCoordinator, normalize_mac
from .entity import IStoreOSEntity, clients_device

TRACK_PREFIX = "track_"


def _tracker_mac(coordinator: IStoreOSCoordinator, unique_id: str | None) -> str:
    """从注册表 unique_id 里取出终端 MAC；不是终端追踪实体的返回空串。

    兼容 v1.0 的裸 MAC 与 v1.1+ 的 DOMAIN_<标识>_track_<mac> 两种写法。
    """
    uid = unique_id or ""
    prefix = f"{DOMAIN}_{coordinator.mac}_"
    tail = uid[len(prefix):] if uid.startswith(prefix) else uid
    if tail.startswith(TRACK_PREFIX):
        tail = tail[len(TRACK_PREFIX):]
    mac = normalize_mac(tail)
    return mac if mac.count(":") == 5 else ""


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: IStoreOSCoordinator = entry.runtime_data
    added: set[str] = set()  # 本次装载期间已经交给 HA 的终端 MAC

    @callback
    def _known_trackers() -> dict[str, er.RegistryEntry]:
        registry = er.async_get(hass)
        found: dict[str, er.RegistryEntry] = {}
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if not entity.entity_id.startswith("device_tracker."):
                continue
            mac = _tracker_mac(coordinator, entity.unique_id)
            if mac:
                found[mac] = entity
        return found

    @callback
    def _sync() -> None:
        # 协调器已按 CONF_TRACK_ALL / CONF_TRACKERS 过滤出应追踪的客户端
        known = _known_trackers()
        if not coordinator.group_enabled(GROUP_CLIENTS):
            # 分组被关闭才删除实体
            for entity in known.values():
                er.async_get(hass).async_remove(entity.entity_id)
            added.clear()
            return

        current = coordinator.data.get("clients", {}) if coordinator.data else {}
        new_entities: list[IStoreOSTracker] = []
        for mac, client in current.items():
            if mac in added:
                continue
            added.add(mac)
            new_entities.append(IStoreOSTracker(coordinator, mac, client.get("name")))
        # 此前追踪过、此刻不在集合里的终端：实体照常加回，由 is_connected 报「离家」
        for mac, entity in known.items():
            if mac in added:
                continue
            added.add(mac)
            new_entities.append(
                IStoreOSTracker(coordinator, mac, entity.name or entity.original_name)
            )
        if new_entities:
            async_add_entities(new_entities, True)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class IStoreOSTracker(IStoreOSEntity, ScannerEntity):
    """LAN 终端在线追踪（路由器 ARP 来源）。"""

    _attr_has_entity_name = False
    _attr_source_type = SourceType.ROUTER
    _attr_entity_registry_enabled_default = True
    # 属性名的中英翻译挂在 entity.device_tracker.client 下（strings.json / translations），
    # 前端详情页按它显示「IP 地址」「接入网口」等，而不是裸露的英文键名
    _attr_translation_key = "client"
    data_group = GROUP_CLIENTS

    def __init__(
        self, coordinator: IStoreOSCoordinator, mac: str, name: str | None
    ) -> None:
        # 基类 unique_id = f"{DOMAIN}_{mac}_{uid}"（标识用稳定 MAC，非 IP）
        super().__init__(coordinator, f"{TRACK_PREFIX}{mac}", clients_device(coordinator))
        self._mac = mac
        self._fallback_name = name

    @property
    def _client(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("clients", {}).get(self._mac, {})

    @property
    def name(self) -> str | None:
        return self._client.get("name") or self._fallback_name or self._mac

    @property
    def entity_registry_enabled_default(self) -> bool:
        # 追踪器只为「确实走本路由上网」的终端建，建了就该是启用的。
        # HA 2026.10 的 ScannerEntity 会把「没被别的集成登记过 MAC」的追踪器默认禁用，
        # 用属性而不是 _attr_ 写法，两版 HA 下都是启用。
        return True

    @property
    def is_connected(self) -> bool:
        # 集合里只有在线的终端和离线宽限期内的终端（offline_buffering），两者都算在家；
        # 宽限期过后终端从集合里消失，这里才变成离家
        return bool(self._client)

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
            # 离线宽限期内沿用上一轮数据、仍算在家
            "buffered": bool(client.get("offline_buffering", False)),
        }
        # 无线终端附加信息（有 iwinfo assoclist 数据才出现）。
        # 键名用英文，方便模板引用；显示名走翻译（entity.device_tracker.client）
        for key in ("rssi", "rx_rate", "tx_rate", "band", "connected_time"):
            if (value := client.get(key)) is not None:
                attrs[key] = value
        return attrs
