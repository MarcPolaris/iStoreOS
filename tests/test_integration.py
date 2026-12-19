"""端到端：走 HA 的真实装载流程，覆盖修复单的第 1–7 项以及入口 / 选项流程。

对应修复单：
1 / 2  终端追踪：离线宽限生效，过了宽限实体保留并显示离家，回来再变在家
3      某一组采集失败只影响该组实体，且下一次心跳就重试
4      无线开关：状态读路由器实际配置
5      无线客户端数按 iwinfo assoclist 统计
6      WAN 在线看接口是否 up
7      切回旁路由时清掉主路由专属实体
11     服务名连字符 / 下划线等价
12     路由器 MAC 持久化，IP 标识迁移不丢重命名
13     设备信息来自 system.board，管理页地址跟随端口和 SSL
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.const import (
    STATE_HOME,
    STATE_NOT_HOME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import translation
from homeassistant.util import dt as dt_util

from custom_components.istoreos_router.api import IStoreOSApi
from custom_components.istoreos_router.const import (
    CONF_ENABLED_SERVICES,
    CONF_LATENCY_TARGET,
    CONF_TRACKERS,
    DOMAIN,
    GROUP_CLIENTS,
    GROUP_STORAGE,
    MODE_MAIN,
)
from conftest import FakeRouter
from helpers import (
    HOST,
    MAC,
    advance,
    client,
    entity_id_for,
    entries,
    tracker_id,
    interface,
    make_entry,
    setup_router,
    suffixes,
)

A, A_IP = "11:22:33:44:55:01", "192.168.2.34"
B, B_IP = "11:22:33:44:55:02", "192.168.2.35"


# --------------------------------------------------------------------- 1 / 2 终端追踪
async def test_tracker_grace_then_away_entity_survives_and_returns(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    client(router, B, B_IP)
    entry = await setup_router(hass, make_entry())
    tracker = tracker_id(hass, entry, A)
    count = entity_id_for(hass, entry, "arp_total")
    assert tracker is not None
    assert hass.states.get(tracker).state == STATE_HOME
    assert hass.states.get(count).state == "2"

    # A 不再走旁路由：宽限期（10 分钟）内仍算在家，只是标记为缓冲
    router.routed.discard(A_IP)
    await advance(hass)
    state = hass.states.get(tracker)
    assert state.state == STATE_HOME
    assert state.attributes["buffered"] is True
    assert hass.states.get(count).state == "2"

    # 过了宽限期：显示离家，实体还在
    await advance(hass, 11 * 60)
    assert hass.states.get(tracker).state == STATE_NOT_HOME
    assert tracker_id(hass, entry, A) == tracker
    assert hass.states.get(count).state == "1"

    # 回来：同一个实体变回在家，不是新建一个
    router.routed.add(A_IP)
    await advance(hass)
    assert hass.states.get(tracker).state == STATE_HOME
    assert hass.states.get(tracker).attributes["buffered"] is False
    assert hass.states.get(count).state == "2"
    assert len([e for e in entries(hass, entry) if e.entity_id.startswith("device_tracker.")]) == 2


async def test_grace_zero_means_immediately_away(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    entry = await setup_router(hass, make_entry(options={"offline_grace": 0}))
    tracker = tracker_id(hass, entry, A)
    router.routed.discard(A_IP)
    await advance(hass)
    assert hass.states.get(tracker).state == STATE_NOT_HOME


async def test_tracker_keeps_user_rename_and_area_across_offline_and_reload(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    entry = await setup_router(hass, make_entry())
    tracker = tracker_id(hass, entry, A)
    area = ar.async_get(hass).async_create("客厅")
    er.async_get(hass).async_update_entity(tracker, name="客厅电视", area_id=area.id)

    router.routed.discard(A_IP)
    await advance(hass, 11 * 60)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    # 重启 HA 后实体照样在：名字、区域都还在，状态离家
    assert tracker_id(hass, entry, A) == tracker
    reg_entry = er.async_get(hass).async_get(tracker)
    assert reg_entry.name == "客厅电视"
    assert reg_entry.area_id == area.id
    assert hass.states.get(tracker).state == STATE_NOT_HOME
    assert hass.states.get(tracker).attributes["friendly_name"] == "客厅电视"

    router.routed.add(A_IP)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    await advance(hass)
    assert hass.states.get(tracker).state == STATE_HOME
    assert hass.states.get(tracker).attributes["friendly_name"] == "客厅电视"


async def test_new_client_gets_tracker_without_reload(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    entry = await setup_router(hass, make_entry())
    assert tracker_id(hass, entry, B) is None
    client(router, B, B_IP)
    await advance(hass)
    tracker = tracker_id(hass, entry, B)
    assert tracker is not None
    assert hass.states.get(tracker).state == STATE_HOME


async def test_named_tracker_from_options(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP, routed=False)
    entry = await setup_router(
        hass, make_entry(options={CONF_TRACKERS: {A: {"name": "NAS"}}})
    )
    tracker = tracker_id(hass, entry, A)
    assert hass.states.get(tracker).attributes["friendly_name"].endswith("NAS")
    assert hass.states.get(tracker).state == STATE_HOME


async def test_attribute_translations_loaded(hass: HomeAssistant) -> None:
    await setup_router(hass, make_entry())
    strings = await translation.async_get_translations(
        hass, "zh-Hans", "entity", {"istoreos_router"}
    )
    key = "component.istoreos_router.entity.device_tracker.client.state_attributes"
    assert strings[f"{key}.ip.name"] == "IP 地址"
    assert strings[f"{key}.buffered.name"] == "离线宽限中"
    assert strings[f"{key}.rssi.name"] == "信号强度 (dBm)"
    assert strings[f"{key}.in_zones.name"] == "所在区域"


# --------------------------------------------------------------------- 3 分组隔离
async def test_storage_failure_only_takes_down_storage_and_retries_next_heartbeat(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    entry = await setup_router(hass, make_entry())
    await advance(hass)  # 第二次采集才有 CPU 使用率
    disk = entity_id_for(hass, entry, "disk_/_total")
    cpu = entity_id_for(hass, entry, "cpu_pct")
    assert hass.states.get(cpu).state == "40.0"

    router.exec_fail.add(("/bin/df",))
    await advance(hass)
    coordinator = entry.runtime_data
    assert coordinator.last_update_success is True
    assert GROUP_STORAGE in coordinator.data["errors"]
    assert hass.states.get(disk).state == STATE_UNAVAILABLE
    assert hass.states.get(cpu).state == "40.0"
    assert hass.states.get(tracker_id(hass, entry, A)).state == STATE_HOME

    # 修好后下一次心跳（而不是再等一个完整间隔）就恢复
    router.exec_fail.clear()
    await advance(hass, 20)
    assert not coordinator.data["errors"]
    assert hass.states.get(disk).state != STATE_UNAVAILABLE


async def test_clients_failure_does_not_mask_system_failure_and_vice_versa(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    client(router, A, A_IP)
    entry = await setup_router(hass, make_entry())
    tracker = tracker_id(hass, entry, A)
    cpu = entity_id_for(hass, entry, "cpu_pct")

    # 终端档失败、系统档正常：追踪器不可用，系统实体照常
    router.exec_fail.add(("/usr/bin/awk",))
    router.exec_fail.add(("/bin/cat", "/proc/net/arp"))
    await advance(hass)
    assert entry.runtime_data.last_update_success is True
    assert GROUP_CLIENTS in entry.runtime_data.data["errors"]
    assert hass.states.get(tracker).state == STATE_UNAVAILABLE
    assert hass.states.get(cpu).state == "40.0"

    # 整台路由器都读不到：协调器报告失败，全部不可用
    router.fail.update({"get_system_info", "get_interfaces", "get_services"})
    router.exec_fail.add(("/bin/df",))
    await advance(hass)
    assert entry.runtime_data.last_update_success is False
    assert hass.states.get(cpu).state == STATE_UNAVAILABLE

    # 恢复
    router.fail.clear()
    router.exec_fail.clear()
    await advance(hass)
    assert entry.runtime_data.last_update_success is True
    assert hass.states.get(cpu).state == "40.0"
    assert hass.states.get(tracker).state == STATE_HOME


async def test_no_repoll_within_interval(hass: HomeAssistant, router: FakeRouter) -> None:
    await setup_router(hass, make_entry())
    assert router.count("get_system_info") == 1
    await advance(hass, 5)
    assert router.count("get_system_info") == 1
    await advance(hass, 20)
    assert router.count("get_system_info") == 2


# --------------------------------------------------------------------- 6 / 5 / 4 主路由
def _main_router(router: FakeRouter) -> None:
    router.interfaces = [
        interface("lan", ip="192.168.2.2"),
        interface("wan", up=False, ip="10.0.0.5"),
    ]


async def test_wan_online_follows_interface_up(hass: HomeAssistant, router: FakeRouter) -> None:
    _main_router(router)
    entry = await setup_router(hass, make_entry(mode=MODE_MAIN))
    wan = entity_id_for(hass, entry, "wan_online")
    assert wan is not None
    assert hass.states.get(wan).state == STATE_OFF  # 有 IP 但接口没 up
    router.interfaces[1]["up"] = True
    await advance(hass)
    assert hass.states.get(wan).state == STATE_ON
    assert hass.states.get(entity_id_for(hass, entry, "wan_ip")).state == "10.0.0.5"


async def test_wan_online_created_without_ip(hass: HomeAssistant, router: FakeRouter) -> None:
    _main_router(router)
    router.interfaces[1]["ipv4-address"] = []
    entry = await setup_router(hass, make_entry(mode=MODE_MAIN))
    assert hass.states.get(entity_id_for(hass, entry, "wan_online")).state == STATE_OFF


async def test_wireless_clients_counts_assoc_list(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    _main_router(router)
    # 旧版 netifd：顶层 2 个 radio + 2 个 SSID 接口；真正关联的终端只有 2 个
    router.wireless_extra = {
        "radio0": {"disabled": False, "config": {"mode": "ap"}},
        "radio1": {"disabled": False, "config": {"mode": "ap"}},
        "phy0-ap0": {"config": {"mode": "ap"}},
        "phy0-ap1": {"config": {"mode": "ap"}},
    }
    router.assoc = {A: {"signal": -50}, B: {"signal": -60}}
    entry = await setup_router(hass, make_entry(mode=MODE_MAIN))
    assert hass.states.get(entity_id_for(hass, entry, "wifi_clients")).state == "2"


async def test_wifi_switch_reads_router_state_and_toggles(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    _main_router(router)
    router.uci_wireless = {
        "radio0": {".type": "wifi-device", "disabled": "1"},
        "default_radio0": {".type": "wifi-iface"},
    }
    entry = await setup_router(hass, make_entry(mode=MODE_MAIN))
    switch = entity_id_for(hass, entry, "wifi_enable")
    assert hass.states.get(switch).state == STATE_OFF

    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == STATE_ON
    sets = [c for c in router.calls if c[:3] == ("call", "uci", "set")]
    assert sets == [
        ("call", "uci", "set", {"config": "wireless", "section": "radio0", "values": {"disabled": "0"}})
    ]
    assert ("exec", "/sbin/wifi", "reload") in router.calls

    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await advance(hass, 12)  # 紧接着的第二次刷新会被协调器去抖（10 秒）后执行
    assert hass.states.get(switch).state == STATE_OFF

    # uci.set 被拒：报错，不悄悄假装成功
    router.uci_set_accept = set()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert router.reverts >= 1


async def test_main_only_entities_removed_in_side_mode(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{DOMAIN}_{HOST}_wan_online",
        config_entry=entry,
        suggested_object_id="wan_online",
    )
    await setup_router(hass, entry)
    assert not any(s.endswith("wan_online") for s in suffixes(hass, entry))


# --------------------------------------------------------------------- 9 / 11 服务
async def test_service_switch_uses_real_service_name(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(
        hass, make_entry(options={CONF_ENABLED_SERVICES: ["iptv_sniffer"]})
    )
    switch = entity_id_for(hass, entry, "svc_iptv_sniffer")
    button = entity_id_for(hass, entry, "restart_iptv_sniffer")
    assert hass.states.get(switch).state == STATE_OFF

    router.services["iptv-sniffer"]["running"] = True
    await advance(hass)
    assert hass.states.get(switch).state == STATE_ON

    router.services["iptv-sniffer"]["running"] = False
    await advance(hass)
    assert hass.states.get(switch).state == STATE_OFF
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == STATE_ON  # 以路由器实际状态为准
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert ("manage_service", "iptv-sniffer", "start") in router.calls
    assert ("manage_service", "iptv-sniffer", "stop") in router.calls
    assert ("manage_service", "iptv-sniffer", "restart") in router.calls


async def test_no_service_switches_when_nothing_selected(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry(options={CONF_ENABLED_SERVICES: []}))
    assert not any(s.startswith(("svc_", "restart_")) for s in suffixes(hass, entry))


async def test_services_polled_once_per_refresh(hass: HomeAssistant, router: FakeRouter) -> None:
    await setup_router(hass, make_entry())
    await advance(hass)
    assert router.count("get_services") == 2


async def test_service_group_failure_makes_switches_unavailable_not_off(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry(options={CONF_ENABLED_SERVICES: ["openclash"]}))
    switch = entity_id_for(hass, entry, "svc_openclash")
    assert hass.states.get(switch).state == STATE_ON
    router.fail.add("get_services")
    await advance(hass)
    assert hass.states.get(switch).state == STATE_UNAVAILABLE


# --------------------------------------------------------------------- 8 网口 / 磁盘
async def test_virtual_interfaces_hidden_and_new_one_added_later(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry())
    got = suffixes(hass, entry)
    assert not any(
        f"_{n}_" in s or s.startswith(f"if_{n}_")
        for s in got
        for n in ("lo", "dheth0", "dummy0", "loopback")
    )
    assert len([s for s in got if s.startswith("if_eth0_")]) == 7  # 速率 + 6 个计数
    assert hass.states.get(entity_id_for(hass, entry, "if_lan_up")).state == STATE_ON
    assert hass.states.get(entity_id_for(hass, entry, "if_lan_ip")).state == "192.168.2.2"

    router.net_devices["eth9"] = {"type": "Network device", "speed": "100F", "statistics": {}}
    await advance(hass)
    assert hass.states.get(entity_id_for(hass, entry, "if_eth9_speed")).state == "100"


async def test_user_can_exclude_interfaces(hass: HomeAssistant, router: FakeRouter) -> None:
    entry = await setup_router(hass, make_entry(options={"exclude_interfaces": "eth*, br-lan"}))
    assert not any(s.startswith(("if_eth", "if_br_lan_")) for s in suffixes(hass, entry))


async def test_stale_interface_entity_removed_at_setup(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{DOMAIN}_{MAC}_if_eth7_speed", config_entry=entry, suggested_object_id="eth7_speed"
    )
    await setup_router(hass, entry)
    assert "if_eth7_speed" not in suffixes(hass, entry)


async def test_disks_deduped_and_unit_is_mib(hass: HomeAssistant, router: FakeRouter) -> None:
    entry = await setup_router(hass, make_entry())
    mounts = {s[len("disk_"):].rsplit("_", 1)[0] for s in suffixes(hass, entry) if s.startswith("disk_")}
    assert mounts == {"/", "/mnt", "/boot"}  # /overlay、/overlay/upper/opt/docker 是同一块盘
    total = hass.states.get(entity_id_for(hass, entry, "disk_/_total"))
    assert total.attributes["unit_of_measurement"] == "MiB"
    assert total.state == str(round(29822624 / 1024, 1))


async def test_boot_time_sensor(hass: HomeAssistant, router: FakeRouter) -> None:
    entry = await setup_router(hass, make_entry())
    boot = entity_id_for(hass, entry, "boot_time")
    first = dt_util.parse_datetime(hass.states.get(boot).state)
    await advance(hass)
    assert dt_util.parse_datetime(hass.states.get(boot).state) == first  # 没重启就不抖动
    router.uptime = 60
    await advance(hass)
    assert dt_util.parse_datetime(hass.states.get(boot).state) > first


# --------------------------------------------------------------------- 12 / 13 标识与设备信息
async def test_router_mac_persisted_and_identity_stable(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry())
    assert entry.data["mac"] == MAC
    before = suffixes(hass, entry)
    assert "cpu_pct" in before

    # 某次启动读不到 MAC：沿用上次保存的，实体不换 unique_id
    router.mac = ""
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.mac == MAC
    assert suffixes(hass, entry) == before


async def test_ip_identity_migrated_without_losing_rename(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    hub = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, HOST)}, name="系统概览"
    )
    sensor = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_{HOST}_cpu_pct",
        config_entry=entry,
        device_id=hub.id,
        suggested_object_id="cpu_pct",
    )
    ent_reg.async_update_entity(sensor.entity_id, name="处理器")

    await setup_router(hass, entry)
    await advance(hass)
    migrated = ent_reg.async_get(sensor.entity_id)
    assert migrated.unique_id == f"{DOMAIN}_{MAC}_cpu_pct"
    assert migrated.name == "处理器"
    assert hass.states.get(sensor.entity_id).state == "40.0"
    assert dev_reg.async_get_device_by_identifier((DOMAIN, MAC), entry.entry_id) is not None


async def test_device_info_from_board_and_url_follows_port_and_ssl(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry(port=8080))
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, MAC), entry.entry_id)
    assert device.model == "QEMU Standard PC (Q35 + ICH9, 2009)"
    assert device.hw_version == "Intel(R) N150"
    assert device.sw_version == "iStoreOS 25.12.6 2026112721"
    assert device.configuration_url == f"http://{HOST}:8080"

    # 固件升级后下一次轮询就同步，不用重启 HA
    router.release["description"] = "iStoreOS 26.1.0 2027010101"
    await advance(hass)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, MAC), entry.entry_id)
    assert device.sw_version == "iStoreOS 26.1.0 2027010101"

    # HTTPS：默认端口不带端口号
    entry = await setup_router(
        hass, make_entry(use_ssl=True, port=443, entry_id="istoreos_test_entry_ssl")
    )
    assert entry.runtime_data.configuration_url == f"https://{HOST}"


async def test_latency_target_option_is_used(
    hass: HomeAssistant, router: FakeRouter
) -> None:
    entry = await setup_router(hass, make_entry(options={CONF_LATENCY_TARGET: "1.1.1.1"}))
    assert hass.states.get(entity_id_for(hass, entry, "wan_latency")).state == "12.5"
    assert ("latency_target", "1.1.1.1") in router.calls


# --------------------------------------------------------------------- 10 选项页
async def test_options_flow_keeps_services_router_did_not_list(
    hass: HomeAssistant, router: FakeRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = await setup_router(
        hass, make_entry(options={CONF_ENABLED_SERVICES: ["iptv_sniffer", "passwall"]})
    )
    # 路由器此刻只列得出 dockerd（拉取不全 / 插件暂时没装）
    monkeypatch.setattr(IStoreOSApi, "get_services", AsyncMock(return_value={"dockerd": {}}))

    form = await hass.config_entries.options.async_init(entry.entry_id)
    select = form["data_schema"].schema[vol.Optional(CONF_ENABLED_SERVICES)]
    assert {"iptv_sniffer", "passwall", "dockerd"} <= set(select.options)
    marker = next(k for k in form["data_schema"].schema if k.schema == CONF_ENABLED_SERVICES)
    default = marker.default() if callable(marker.default) else marker.default
    assert default == ["iptv_sniffer", "passwall"]

    # 用户只是打开选项页、什么都没改就保存：勾选的服务不能被悄悄删掉
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], user_input={CONF_ENABLED_SERVICES: ["iptv_sniffer", "passwall"]}
    )
    await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_ENABLED_SERVICES] == ["iptv_sniffer", "passwall"]
    assert entity_id_for(hass, entry, "svc_passwall") is None  # 路由器上没有：不出实体


async def test_options_flow_validates_new_fields(hass: HomeAssistant, router: FakeRouter) -> None:
    entry = await setup_router(hass, make_entry())
    form = await hass.config_entries.options.async_init(entry.entry_id)

    bad = await hass.config_entries.options.async_configure(
        form["flow_id"], user_input={CONF_ENABLED_SERVICES: [], CONF_LATENCY_TARGET: "abc"}
    )
    assert bad["errors"] == {"base": "invalid_latency_target"}

    bad = await hass.config_entries.options.async_configure(
        form["flow_id"],
        user_input={CONF_ENABLED_SERVICES: [], CONF_LATENCY_TARGET: "1.1.1.1", CONF_TRACKERS: "zz"},
    )
    assert bad["errors"] == {"base": "invalid_trackers"}

    ok = await hass.config_entries.options.async_configure(
        form["flow_id"],
        user_input={
            CONF_ENABLED_SERVICES: [],
            CONF_LATENCY_TARGET: "1.1.1.1",
            CONF_TRACKERS: "AA:BB:CC:DD:EE:01=电视\naa:bb:cc:dd:ee:02",
            "exclude_interfaces": "eth1",
        },
    )
    await hass.async_block_till_done()
    assert ok["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_LATENCY_TARGET] == "1.1.1.1"
    assert entry.options[CONF_TRACKERS] == {
        "aa:bb:cc:dd:ee:01": {"name": "电视"},
        "aa:bb:cc:dd:ee:02": {},
    }
    assert entry.options["exclude_interfaces"] == "eth1"
    assert not any(s.startswith("if_eth1_") for s in suffixes(hass, entry))
