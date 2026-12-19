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
    GROUP_INTERFACES,
    GROUP_STORAGE,
    MAIN_ONLY_UNIQUE_SUFFIXES,
    PLATFORMS,
    norm_service,
)
from .coordinator import IStoreOSCoordinator
from .entity import (
    MANUFACTURER,
    SUB_DEVICES,
    interface_uids,
    pick,
    sub_device_id,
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
    # 跨重启、跨 IP 不变的标识。这一轮读不到（临时出错）就沿用上次保存的，
    # 再没有才回退 host——否则某一次读不到，整批实体的 unique_id 都会换成
    # IP 前缀，旧实体全部变成孤儿。
    previous = entry.data.get("mac") or host
    mac = await api.get_router_mac() or entry.data.get("mac") or host
    if entry.data.get("mac") != mac:
        hass.config_entries.async_update_entry(entry, data={**entry.data, "mac": mac})

    scan_interval = int(
        entry.options.get(CONF_SCAN_INTERVAL)
        or entry.data.get(CONF_SCAN_INTERVAL)
        or DEFAULT_SCAN_INTERVAL
    )
    coordinator = IStoreOSCoordinator(hass, entry, api, scan_interval)
    coordinator.mac = mac
    # 把设备/实体标识从旧标识（IP，或换机前的旧 MAC）迁到稳定 MAC，避免整批重挂
    _migrate_identity(hass, entry, coordinator, previous)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # 先落地主设备，子设备 via_device_id 需要它的 id（标识用稳定 MAC）。
    # 型号 / 硬件 / 固件版本来自 system.board，管理页地址跟随条目的地址、端口和 SSL。
    # 这里的名称 / 型号与 entity.system_device / SUB_DEVICES 是同一份，实体挂上来即可归位。
    device_registry = dr.async_get(hass)
    hub = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, mac)},
        name=pick(hass, "系统概览", "System overview"),
        manufacturer=MANUFACTURER,
        model=coordinator.model,
        hw_version=coordinator.hw_version,
        sw_version=coordinator.sw_version,
        configuration_url=coordinator.configuration_url,
    )
    coordinator.device_id = hub.id
    coordinator.mark_device_info_applied()

    # 预建子设备（即使某子设备暂时无实体，也保留分组；空壳在末尾清理）。
    # 分组被关闭的子设备不建。
    for key, (name, name_en, model) in SUB_DEVICES.items():
        if not coordinator.group_enabled(key):
            continue
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={sub_device_id(coordinator, key)},
            name=pick(hass, name, name_en),
            manufacturer=MANUFACTURER,
            model=model,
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
    hass: HomeAssistant,
    entry: IStoreOSConfigEntry,
    coordinator: IStoreOSCoordinator,
    previous: str | None,
) -> None:
    """把设备/实体标识从旧标识（IP，或换机前的旧 MAC）迁到当前稳定 MAC。

    previous 是上一次用的标识；与当前标识相同（或取不到 MAC 回退成 IP）则跳过，
    保持现状。只处理本集成名下、带旧标识前缀的设备与实体。
    """
    mac = coordinator.mac
    if not mac or not previous or previous == mac:
        return
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)

    # 设备：(DOMAIN, 旧标识) / (DOMAIN, 旧标识_<suffix>) → (DOMAIN, mac) / (DOMAIN, mac_<suffix>)
    for device in list(dr.async_entries_for_config_entry(device_registry, entry.entry_id)):
        new_ids: set[tuple[str, str]] = set()
        changed = False
        for ident in device.identifiers:
            if ident[0] == DOMAIN and (
                ident[1] == previous or ident[1].startswith(f"{previous}_")
            ):
                new_ids.add((DOMAIN, f"{mac}{ident[1][len(previous):]}"))
                changed = True
            else:
                new_ids.add(ident)
        if changed:
            device_registry.async_update_device(device.id, new_identifiers=new_ids)

    # 实体：unique_id 前缀 {DOMAIN}_{旧标识}_ → {DOMAIN}_{mac}_
    prefix = f"{DOMAIN}_{previous}_"
    new_prefix = f"{DOMAIN}_{mac}_"
    for ent in list(er.async_entries_for_config_entry(entity_registry, entry.entry_id)):
        if ent.unique_id and ent.unique_id.startswith(prefix):
            new_uid = new_prefix + ent.unique_id[len(prefix):]
            if new_uid != ent.unique_id:
                entity_registry.async_update_entity(ent.entity_id, new_unique_id=new_uid)


def _cleanup_stale_entities(
    hass: HomeAssistant, entry: IStoreOSConfigEntry, coordinator: IStoreOSCoordinator
) -> None:
    """删除残留实体：被关闭分组的、模式切换专属的、已消失的挂载点/网口、取消勾选的服务。

    某一组这一轮没读到数据（errors 里有它）就不清理它的实体：此时的数据是旧的
    或不全的，按它清理等于一次瞬时失败就把实体的名字、区域和历史连带删掉。
    """
    reg = er.async_get(hass)
    data = coordinator.data or {}
    errors = data.get("errors") or {}
    # 分组被关闭：该组设备上的实体全部清理
    dev_reg = dr.async_get(hass)
    disabled_device_ids: set[str] = set()
    if not coordinator.group_enabled("system"):
        if coordinator.device_id:
            disabled_device_ids.add(coordinator.device_id)
    for key in ("interfaces", "storage", "services", "clients"):
        if coordinator.group_enabled(key):
            continue
        # 新版 HA 里 async_get_device 已弃用、从集成代码调用会直接抛错，改用条目内的遍历
        ident = (DOMAIN, f"{coordinator.mac}_{key}")
        dev = next(
            (d for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id) if ident in d.identifiers),
            None,
        )
        if dev:
            disabled_device_ids.add(dev.id)

    # 「隐藏不可用传感器」开启且当前没有温度源：清掉旧 CPU 温度实体
    cpu_temp_present = (data.get("system") or {}).get("cpu_temp") is not None
    drop_cpu_temp = coordinator.hide_unavailable and not cpu_temp_present

    # 接口 / 挂载点：只保留当前数据里仍然存在的；对应分组这一轮没读到则不动
    if_uids = None if GROUP_INTERFACES in errors else interface_uids(data)
    valid_mounts = None if GROUP_STORAGE in errors else {d["mount"] for d in (data.get("disks") or [])}
    # 服务：只删「选项里取消勾选」的。勾选了但此刻路由器上没列出来的保留
    # （可能只是这次没读到），不因为读不到就删实体
    configured = {norm_service(s) for s in coordinator.configured_services}
    base = f"{DOMAIN}_{coordinator.mac}_"
    disk_keys = ("percent", "total", "used", "free")
    for ent in list(er.async_entries_for_config_entry(reg, entry.entry_id)):
        uid = ent.unique_id or ""
        tail = uid[len(base):] if uid.startswith(base) else None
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
        # 已消失的网口 / 无线接口（含回环、被排除的网口）
        if if_uids is not None and tail is not None and tail.startswith(("if_", "radio_")):
            if tail not in if_uids:
                reg.async_remove(ent.entity_id)
            continue
        # 服务开关/重启按钮：只删取消勾选的
        if tail is not None and tail.startswith(("svc_", "restart_")):
            name = tail.split("_", 1)[1]
            if norm_service(name) not in configured:
                reg.async_remove(ent.entity_id)
            continue
        # 磁盘实体：只保留当前挂载点 + 新格式，旧格式与已消失挂载点清掉
        if valid_mounts is not None and tail is not None and tail.startswith("disk_"):
            rest = tail[len("disk_"):]
            keep = False
            for key in disk_keys:
                sfx = f"_{key}"
                if rest.endswith(sfx):
                    if rest[: -len(sfx)] in valid_mounts:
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
