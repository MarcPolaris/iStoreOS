"""测试辅助：装载集成、拨快时钟、按 unique_id 后缀找实体。"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.istoreos_router.const import DOMAIN
from conftest import KEY_FREEZER, FakeRouter

HOST = "192.168.2.2"
MAC = "aa:bb:cc:dd:ee:ff"


def make_entry(
    *,
    mode: str = "side",
    options: dict[str, Any] | None = None,
    port: int = 80,
    use_ssl: bool = False,
    entry_id: str = "istoreos_test_entry",
) -> MockConfigEntry:
    opts: dict[str, Any] = {
        "router_mode": mode,
        "enabled_services": ["iptv_sniffer", "openclash"],
        "offline_grace": 10,
    }
    opts.update(options or {})
    return MockConfigEntry(
        domain=DOMAIN,
        title="iStoreOS",
        unique_id=HOST,
        entry_id=entry_id,
        data={
            "host": HOST,
            "username": "root",
            "password": "secret",
            "port": port,
            "use_ssl": use_ssl,
            "verify_ssl": False,
            "ubus_path": "/ubus",
        },
        options=opts,
    )


async def setup_router(
    hass: HomeAssistant, entry: MockConfigEntry
) -> MockConfigEntry:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def advance(hass: HomeAssistant, seconds: float = 30) -> None:
    """把时钟拨快 seconds 秒，触发协调器的定时刷新。

    HA 测试框架的 async_fire_time_changed 只负责把到点的定时器提前执行，
    假时钟要自己拨（freezer.tick），否则协调器按 dt_util.utcnow() 判断的
    「是否到了刷新间隔」永远不会到点。
    """
    hass.data[KEY_FREEZER].tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    await hass.async_block_till_done()


def entries(hass: HomeAssistant, entry: MockConfigEntry) -> list[er.RegistryEntry]:
    return list(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id))


def entity_id_for(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> str | None:
    for ent in entries(hass, entry):
        if ent.unique_id and ent.unique_id.endswith("_" + suffix):
            return ent.entity_id
    return None


def suffixes(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """本集成名下实体的 unique_id 后缀（不含 DOMAIN_<MAC>_ 前缀）。"""
    prefix = f"{DOMAIN}_{MAC}_"
    return {
        e.unique_id[len(prefix):]
        for e in entries(hass, entry)
        if e.unique_id and e.unique_id.startswith(prefix)
    }


def tracker_id(hass: HomeAssistant, entry: MockConfigEntry, mac: str) -> str | None:
    """终端追踪实体的 entity_id。

    HA 的设备追踪平台会把 ScannerEntity 的 unique_id 登记成「裸 MAC」，
    所以不能按 DOMAIN_<MAC>_track_<mac> 前缀找；两种历史写法都认。
    """
    for ent in entries(hass, entry):
        if not ent.entity_id.startswith("device_tracker."):
            continue
        if ent.unique_id in (mac, f"{DOMAIN}_{MAC}_track_{mac}"):
            return ent.entity_id
    return None


def interface(dev: str, *, up: bool = True, ip: str | None = None) -> dict[str, Any]:
    return {
        "interface": dev,
        "up": up,
        "proto": "static",
        "ipv4-address": [{"address": ip}] if ip else [],
        "device": dev if dev != "lan" else "br-lan",
        "l3_device": dev if dev != "lan" else "br-lan",
    }


def client(router: FakeRouter, mac: str, ip: str, *, routed: bool = True) -> None:
    router.add_client(mac, ip, routed=routed)
