"""API 层单元测试：会话失效重登、无线开关的 uci 参数、exec 退出码、磁盘去重等。

对应修复单：
4      uci.set 参数（新版 values / 旧版 option+value），失败回退并撤销
9      get_services 一次刷新只调用一次（在 test_integration 里）
低优先级：exec 忽略退出码、延迟目标写死、ARP 兜底过滤漏掉 172.16–31、磁盘重复
"""
from __future__ import annotations

import time
import types
from typing import Any

import pytest

from conftest import PATCHED
from custom_components.istoreos_router.api import (
    IStoreOSApi,
    IStoreOSApiError,
    IStoreOSAuthError,
)

# conftest 的 router 夹具会把 IStoreOSApi 的采集方法换成假路由器；
# 这里的单元测试要测的是真实实现，所以在模块导入时（夹具生效前）先留一份
REAL = {name: IStoreOSApi.__dict__[name] for name in PATCHED}

RADIOS = {
    "radio0": {".type": "wifi-device", "disabled": "1"},
    "radio1": {".type": "wifi-device", "disabled": "1"},
    "default_radio0": {".type": "wifi-iface"},
}


def _async_value(value: Any) -> Any:
    async def _rpc(method: str, params: list[Any], req_id: int = 1) -> Any:
        return value

    return _rpc


def make_api(monkeypatch: pytest.MonkeyPatch, handler: Any) -> tuple[IStoreOSApi, list[Any]]:
    """构造一个不联网的 API 客户端：_rpc 交给 handler，并记下所有调用。"""
    api = IStoreOSApi(None, "192.168.2.2", "root", "secret")
    for name, func in REAL.items():
        monkeypatch.setattr(api, name, types.MethodType(func, api))
    api._session_id = "sid-old"
    api._last_relogin = time.monotonic()
    log: list[Any] = []

    async def fake_rpc(method: str, params: list[Any], req_id: int = 1) -> Any:
        log.append(params)
        if params[1:3] == ["session", "login"]:
            return [0, {"ubus_rpc_session": "sid-new"}]
        return handler(params)

    monkeypatch.setattr(api, "_rpc", fake_rpc)
    return api, log


def logins(log: list[Any]) -> int:
    return sum(1 for p in log if p[1:3] == ["session", "login"])


# --------------------------------------------------------------------- 会话失效
async def test_relogin_and_retry_when_session_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(params: list[Any]) -> Any:
        if params[0] == "sid-old":
            return [4]  # rpcd 对失效会话返回 PERMISSION_DENIED
        return [0, {"ok": 1}]

    api, log = make_api(monkeypatch, handler)
    api._last_relogin = time.monotonic() - 120
    assert await api.call("system", "info") == {"ok": 1}
    assert logins(log) == 1
    assert log[-1][0] == "sid-new"  # 重试用的是新会话


async def test_real_acl_denial_relogins_once_then_raises_and_cools_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, log = make_api(monkeypatch, lambda params: [4])
    api._last_relogin = time.monotonic() - 120
    with pytest.raises(IStoreOSApiError):
        await api.call("file", "read", {"path": "/etc/shadow"})
    assert logins(log) == 1
    # 冷却期内再被拒不重复登录，避免每个被拒的调用都去登录一次
    with pytest.raises(IStoreOSApiError):
        await api.call("file", "read", {"path": "/etc/shadow"})
    assert logins(log) == 1


async def test_unsupported_status_is_not_treated_as_expired_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, log = make_api(monkeypatch, lambda params: [6])
    api._last_relogin = time.monotonic() - 120
    with pytest.raises(IStoreOSApiError):
        await api.call("iwinfo", "scan")
    assert logins(log) == 0


async def test_login_failure_surfaces_as_auth_error(monkeypatch: pytest.MonkeyPatch) -> None:
    api, _ = make_api(monkeypatch, None)
    monkeypatch.setattr(api, "_rpc", _async_value([6, {"message": "Access denied"}]))
    with pytest.raises(IStoreOSAuthError):
        await api.login()


# --------------------------------------------------------------------- 无线开关参数
def _uci_handler(accept: set[str]) -> Any:
    def handler(params: list[Any]) -> Any:
        obj, method = params[1:3]
        if (obj, method) == ("uci", "get"):
            return [0, {"values": RADIOS}]
        if (obj, method) == ("uci", "set"):
            params_ = params[3]
            style = "values" if "values" in params_ else "option"
            return [0] if style in accept else [4]
        return [0]

    return handler


async def test_set_wifi_uses_section_plus_values_and_skips_ssid_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, log = make_api(monkeypatch, _uci_handler({"values"}))
    await api.set_wifi(True)
    sets = [p[3] for p in log if p[1:3] == ["uci", "set"]]
    assert sets == [
        {"config": "wireless", "section": "radio0", "values": {"disabled": "0"}},
        {"config": "wireless", "section": "radio1", "values": {"disabled": "0"}},
    ]
    calls = [p[1:3] for p in log]
    assert calls.index(["uci", "commit"]) < calls.index(["file", "exec"])
    assert [p[3] for p in log if p[1:3] == ["file", "exec"]] == [
        {"command": "/sbin/wifi", "params": ["reload"]}
    ]


async def test_set_wifi_falls_back_to_old_option_value_style(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, log = make_api(monkeypatch, _uci_handler({"option"}))
    await api.set_wifi(False)
    sets = [p[3] for p in log if p[1:3] == ["uci", "set"]]
    assert sets[-2:] == [
        {"config": "wireless", "section": "radio0", "option": "disabled", "value": "1"},
        {"config": "wireless", "section": "radio1", "option": "disabled", "value": "1"},
    ]
    assert ["uci", "revert"] in [p[1:3] for p in log]  # 新写法失败后撤销
    assert ["uci", "commit"] in [p[1:3] for p in log]


async def test_set_wifi_both_styles_rejected_reverts_and_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, log = make_api(monkeypatch, _uci_handler(set()))
    with pytest.raises(IStoreOSApiError, match="ACL"):
        await api.set_wifi(True)
    calls = [p[1:3] for p in log]
    assert ["uci", "revert"] in calls
    assert ["uci", "commit"] not in calls
    assert ["file", "exec"] not in calls


async def test_set_wifi_without_radio_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    api, _ = make_api(
        monkeypatch, lambda params: [0, {"values": {"default_radio0": {".type": "wifi-iface"}}}]
    )
    with pytest.raises(IStoreOSApiError, match="radio"):
        await api.set_wifi(True)


# --------------------------------------------------------------------- exec 退出码
async def test_exec_raises_when_command_fails_without_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, _ = make_api(
        monkeypatch, lambda params: [0, {"code": 1, "stdout": "", "stderr": "boom"}]
    )
    with pytest.raises(IStoreOSApiError, match="退出码 1"):
        await api.exec("/bin/df", "-k")


async def test_exec_keeps_partial_output(monkeypatch: pytest.MonkeyPatch) -> None:
    api, _ = make_api(monkeypatch, lambda params: [0, {"code": 1, "stdout": "partial"}])
    assert await api.exec("/bin/ping", "-c", "1", "1.1.1.1") == "partial"


# --------------------------------------------------------------------- 其它
async def test_latency_target_must_be_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    api, log = make_api(monkeypatch, lambda params: [0, {"code": 0, "stdout": "time=1 ms"}])
    assert await api.get_wan_latency("example.com") is None
    assert log == []  # 不合法的目标直接跳过，不往路由器发命令
    assert await api.get_wan_latency("1.1.1.1") == 1.0
    assert log[0][3]["params"][-1] == "1.1.1.1"


async def test_arp_clients_keep_all_private_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    text = (
        "IP address       HW type     Flags       IFace\n"
        "172.30.1.5       0x1         0x2         11:22:33:44:55:01     *        br-lan\n"
        "8.8.8.8          0x1         0x2         11:22:33:44:55:02     *        br-lan\n"
        "192.168.2.34     0x1         0x0         11:22:33:44:55:03     *        br-lan\n"
    )
    api, _ = make_api(monkeypatch, lambda params: [0, {"code": 0, "stdout": text}])
    assert [c["ip"] for c in await api.get_arp_clients()] == ["172.30.1.5"]


async def test_get_services_raises_instead_of_returning_half_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(params: list[Any]) -> Any:
        if params[1:3] == ["rc", "list"]:
            return [0, {"openclash": {"enabled": True, "running": True}, "x.bak": {}}]
        return [4]  # service list 被拒

    api, _ = make_api(monkeypatch, handler)
    with pytest.raises(IStoreOSApiError):
        await api.get_services()


async def test_get_services_merges_rc_and_procd(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(params: list[Any]) -> Any:
        if params[1:3] == ["rc", "list"]:
            return [0, {"openclash": {"enabled": True, "running": True}, "x.bak": {}, "cron": {"enabled": True, "running": True}}]
        return [0, {"openclash": {"instances": {"instance1": {"running": False, "pid": 1}}}}]

    api, _ = make_api(monkeypatch, handler)
    services = await api.get_services()
    assert set(services) == {"openclash", "cron"}
    assert services["openclash"] == {"enabled": True, "running": False}
