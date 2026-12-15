"""iStoreOS 集成入口。"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    IStoreOSApi,
    IStoreOSAuthError,
    IStoreOSConnectionError,
    IStoreOSError,
)
from .const import (
    CONF_PASSWORD,
    CONF_PORT,
    CONF_UBUS_PATH,
    CONF_USE_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_UBUS_PATH,
    DEFAULT_USERNAME,
    DOMAIN,
    MAIN_ONLY_UNIQUE_SUFFIXES,
    PLATFORMS,
)
from .coordinator import IStoreOSCoordinator
from .entity import (
    clients_device,
    interfaces_device,
    services_device,
    storage_device,
)

IStoreOSConfigEntry = ConfigEntry[IStoreOSCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: IStoreOSConfigEntry) -> bool:
    """建立 API / 协调器并转发各平台。"""
    host = entry.data[CONF_HOST]
    username = entry.data.get(CONF_USERNAME, DEFAULT_USERNAME)
    password = entry.data.get(CONF_PASSWORD)
    port = int(entry.data.get(CONF_PORT, DEFAULT_PORT))
    use_ssl = bool(entry.data.get(CONF_USE_SSL, False))
    verify_ssl = bool(entry.data.get(CONF_VERIFY_SSL, True))
    ubus_path = entry.data.get(CONF_UBUS_PATH, DEFAULT_UBUS_PATH)

    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    api = IStoreOSApi(
        session, host, username, password, port, use_ssl, verify_ssl, ubus_path
    )
    try:
        await api.login()
    except IStoreOSAuthError as err:
        # 认证失败不是「等待重试」而是「要用户改密码」：抛 ConfigEntryAuthFailed
        # 后 HA 会直接拉起重新认证流程（config_entries 内部调
        # async_start_reauth_if_available），而不是每 5 秒重试到天荒地老
        raise ConfigEntryAuthFailed(f"iStoreOS 认证失败: {err}") from err
    except IStoreOSConnectionError as err:
        raise ConfigEntryNotReady(f"无法连接 iStoreOS: {err}") from err
    except IStoreOSError as err:
        raise ConfigEntryNotReady(f"iStoreOS 初始化失败: {err}") from err

    # 取稳定标识（网口 MAC）：系统信息没有序列号，IP 又会变，MAC 是唯一
    # 跨重启、跨 IP 不变的标识。取不到时回退 host（不比现状更差）。
    mac = await api.get_router_mac() or host

    scan_interval = int(
        entry.options.get(CONF_SCAN_INTERVAL)
        or entry.data.get(CONF_SCAN_INTERVAL)
        or DEFAULT_SCAN_INTERVAL
    )
    coordinator = IStoreOSCoordinator(hass, entry, api, scan_interval)
    coordinator.mac = mac
    # 把设备/实体标识从旧的 IP 迁移到稳定 MAC，避免 IP 变化时整批重挂
    _migrate_identity(hass, entry, coordinator)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # 先落地主设备，子设备 via_device_id 需要它的 id（标识用稳定 MAC）
    device_registry = dr.async_get(hass)
    hub = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, mac)},
        name="系统概览",
        manufacturer="iStoreOS",
        model=coordinator.model,
        sw_version=coordinator.sw_version,
        configuration_url=f"http://{host}",
    )
    coordinator.device_id = hub.id

    # 预建子设备（即使某子设备暂时无实体，也保留分组；空壳在末尾清理）。
    # 分组被关闭的子设备不建。
    group_builder = {
        "interfaces": interfaces_device,
        "storage": storage_device,
        "services": services_device,
        "clients": clients_device,
    }
    for key, builder in group_builder.items():
        if not coordinator.group_enabled(key):
            continue
        info = builder(coordinator)
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers=info["identifiers"],
            name=info.get("name"),
            manufacturer=info.get("manufacturer"),
            model=info.get("model"),
            via_device_id=coordinator.device_id,
        )

    # 配置条目标题固定为 iStoreOS（Companion App 的「中枢」分组标题）
    if entry.title != "iStoreOS":
        hass.config_entries.async_update_entry(entry, title="iStoreOS")

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # 清理残留实体（模式切换专属 + 已不存在的磁盘挂载点），避免前端 unavailable
    _cleanup_stale_entities(hass, entry, coordinator)

    # 清理无实体的空壳子设备
    _cleanup_empty_subdevices(hass, entry, coordinator)

    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


def _migrate_identity(
    hass: HomeAssistant, entry: IStoreOSConfigEntry, coordinator: IStoreOSCoordinator
) -> None:
    """把设备/实体标识从 IP 迁移到稳定 MAC（IP 变化时不再整批重挂）。

    只处理本集成名下、当前 host 对应的旧标识；MAC 与 host 相同（取不到 MAC
    时回退）则跳过，保持现状。
    """
    mac = coordinator.mac
    host = coordinator.host
    if not mac or mac == host:
        return
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)

    # 设备：(DOMAIN, host) / (DOMAIN, host_<suffix>) → (DOMAIN, mac) / (DOMAIN, mac_<suffix>)
    for device in list(dr.async_entries_for_config_entry(device_registry, entry.entry_id)):
        new_ids: set[tuple[str, str]] = set()
        changed = False
        for ident in device.identifiers:
            if ident[0] != DOMAIN:
                new_ids.add(ident)
            elif ident[1] == host:
                new_ids.add((DOMAIN, mac))
                changed = True
            elif ident[1].startswith(f"{host}_"):
                new_ids.add((DOMAIN, f"{mac}_{ident[1][len(host) + 1:]}"))
                changed = True
            else:
                new_ids.add(ident)
        if changed:
            device_registry.async_update_device(device.id, new_identifiers=new_ids)

    # 实体：unique_id 前缀 {DOMAIN}_{host}_ → {DOMAIN}_{mac}_
    prefix = f"{DOMAIN}_{host}_"
    new_prefix = f"{DOMAIN}_{mac}_"
    for ent in list(er.async_entries_for_config_entry(entity_registry, entry.entry_id)):
        if ent.unique_id and ent.unique_id.startswith(prefix):
            new_uid = new_prefix + ent.unique_id[len(prefix):]
            if new_uid != ent.unique_id:
                entity_registry.async_update_entity(ent.entity_id, new_unique_id=new_uid)


def _cleanup_stale_entities(
    hass: HomeAssistant, entry: IStoreOSConfigEntry, coordinator: IStoreOSCoordinator
) -> None:
    """删除不属于当前模式/当前磁盘列表/当前勾选服务的残留实体。"""
    reg = er.async_get(hass)
    data = coordinator.data or {}
    # 分组被关闭：该组设备上的实体全部清理
    dev_reg = dr.async_get(hass)
    disabled_device_ids: set[str] = set()
    if not coordinator.group_enabled("system"):
        if coordinator.device_id:
            disabled_device_ids.add(coordinator.device_id)
    for key in ("interfaces", "storage", "services", "clients"):
        if coordinator.group_enabled(key):
            continue
        dev = dev_reg.async_get_device(identifiers={(DOMAIN, f"{coordinator.mac}_{key}")})
        if dev:
            disabled_device_ids.add(dev.id)

    # 「隐藏不可用传感器」开启且当前没有温度源：清掉旧 CPU 温度实体
    cpu_temp_present = (data.get("system") or {}).get("cpu_temp") is not None
    drop_cpu_temp = coordinator.hide_unavailable and not cpu_temp_present

    valid_mounts = {d["mount"] for d in (data.get("disks") or [])}
    enabled = set(coordinator.enabled_services)
    host = coordinator.mac
    base = f"{DOMAIN}_{host}_"
    disk_prefix = f"{base}disk_"
    svc_prefix = f"{base}svc_"
    restart_prefix = f"{base}restart_"
    disk_keys = ("percent", "total", "used", "free")
    for ent in list(er.async_entries_for_config_entry(reg, entry.entry_id)):
        uid = ent.unique_id
        # 被关闭分组的设备：实体全清
        if ent.device_id and ent.device_id in disabled_device_ids:
            reg.async_remove(ent.entity_id)
            continue
        if drop_cpu_temp and uid.endswith("_cpu_temp"):
            reg.async_remove(ent.entity_id)
            continue
        if not coordinator.is_main and any(
            uid.endswith(sfx) for sfx in MAIN_ONLY_UNIQUE_SUFFIXES
        ):
            reg.async_remove(ent.entity_id)
            continue
        # 旧的「代理状态」传感器已并入服务开关状态，清掉
        if uid.startswith(f"{base}proxy_"):
            reg.async_remove(ent.entity_id)
            continue
        # 服务开关/重启按钮：只保留当前勾选的服务
        if uid.startswith(svc_prefix) and uid[len(svc_prefix):] not in enabled:
            reg.async_remove(ent.entity_id)
            continue
        if uid.startswith(restart_prefix) and uid[len(restart_prefix):] not in enabled:
            reg.async_remove(ent.entity_id)
            continue
        # 磁盘实体：只保留当前挂载点 + 新格式，旧格式与已消失挂载点清掉
        if uid.startswith(disk_prefix):
            tail = uid[len(disk_prefix):]
            keep = False
            for key in disk_keys:
                sfx = f"_{key}"
                if tail.endswith(sfx):
                    if tail[:-len(sfx)] in valid_mounts:
                        keep = True
                    break
            if not keep:
                reg.async_remove(ent.entity_id)


def _cleanup_empty_subdevices(
    hass: HomeAssistant, entry: IStoreOSConfigEntry, coordinator: IStoreOSCoordinator
) -> None:
    """删除没有任何实体的空壳子设备（如主路由模式下无代理设备）。"""
    registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    used = {
        ent.device_id
        for ent in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        if ent.device_id
    }
    host = coordinator.mac
    for device in list(dr.async_entries_for_config_entry(registry, entry.entry_id)):
        if device.id == coordinator.device_id or device.id in used:
            continue
        if any(
            ident[0] == DOMAIN and ident[1].startswith(f"{host}_")
            for ident in device.identifiers
        ):
            registry.async_remove_device(device.id)


async def _async_reload(hass: HomeAssistant, entry: IStoreOSConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IStoreOSConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
