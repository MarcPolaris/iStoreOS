"""iStoreOS Router 集成测试的公共夹具。

路由器不真连：把 IStoreOSApi 的采集方法换成一份可改的 FakeRouter 数据，
其余全走 HA 的真实流程（config entry → 协调器 → 各平台 → 实体/设备注册表）。
解析类方法（df / ARP / conntrack 的文本解析）保留真实实现，只替换最底层的
exec / call，这样解析逻辑同样被测到。
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from custom_components.istoreos_router.api import (
    IStoreOSApi,
    IStoreOSApiError,
    IStoreOSConnectionError,
)

pytest_plugins = "pytest_homeassistant_custom_component"

# 替换成 FakeRouter 方法的 API 方法；没列在这里的（set_wifi、get_disks、
# get_arp_clients、get_conntrack*）保留真实实现，它们会落到替换过的 exec / call 上
KEY_FREEZER = "istoreos_router_test_freezer"

PATCHED: tuple[str, ...] = (
    "login",
    "get_system_info",
    "get_board",
    "get_router_mac",
    "get_cpu_times",
    "get_cpu_temperature",
    "get_wan_latency",
    "get_interfaces",
    "get_network_devices",
    "get_wifi_radios",
    "get_services",
    "get_wifi_assoc",
    "get_wireless",
    "read_file",
    "exec",
    "call",
    "manage_service",
)


DEFAULT_DF = """Filesystem           1K-blocks      Used Available Use% Mounted on
/dev/root                253840    122528    118208  51% /rom
tmpfs                  2064788      1236   2063552   0% /tmp
/dev/mmcblk0p4        29822624   4711740  23540112  17% /overlay
overlay:/upper        29822624   4711740  23540112  17% /
/dev/mmcblk0p4        29822624   4711740  23540112  17% /overlay/upper/opt/docker
tmpfs                      512         0       512   0% /dev
/dev/mmcblk0p3          31729     21957      9772  69% /mnt
/dev/mmcblk0p1          16384      3908     12476  24% /boot
/dev/mmcblk0p1          16384      3908     12476  24% /boot
"""

# 一套贴近真实旁路由的默认数据
DEFAULT_INTERFACES = [
    {"interface": "lan", "up": True, "proto": "static", "ipv4-address": [{"address": "192.168.2.2"}], "device": "br-lan", "l3_device": "br-lan"},
    {"interface": "loopback", "up": True, "proto": "static", "ipv4-address": [{"address": "127.0.0.1"}], "device": "lo", "l3_device": "lo"},
]
DEFAULT_STATS = {"rx_bytes": 1000, "tx_bytes": 2000, "rx_packets": 10, "tx_packets": 20, "rx_errors": 1, "tx_errors": 0}
DEFAULT_NET_DEVICES = {
    "eth0": {"type": "Network device", "up": True, "speed": None, "statistics": dict(DEFAULT_STATS)},
    "eth1": {"type": "Network device", "up": True, "speed": "1000F", "statistics": dict(DEFAULT_STATS)},
    "br-lan": {"type": "bridge", "up": True, "speed": "10000F", "statistics": dict(DEFAULT_STATS)},
    "lo": {"type": "Network device", "speed": None, "statistics": dict(DEFAULT_STATS)},
    "dheth0": {"type": "Network device", "speed": "10000F", "statistics": dict(DEFAULT_STATS)},
    "dummy0": {"type": "Network device", "speed": None, "statistics": dict(DEFAULT_STATS)},
}
DEFAULT_SERVICES = {
    "openclash": {"enabled": True, "running": True},
    "dockerd": {"enabled": True, "running": True},
    "iptv-sniffer": {"enabled": True, "running": False},
}


class FakeRouter:
    """一份可改的路由器数据，外加记录下来的调用。"""

    def __init__(self) -> None:
        self.mac = "aa:bb:cc:dd:ee:ff"
        self.uptime = 90000
        self.release: dict[str, str] = {
            "distribution": "iStoreOS",
            "version": "25.12.6",
            "revision": "2026112721",
            "description": "iStoreOS 25.12.6 2026112721",
        }
        self.cpu_temp: float | None = None
        self.latency: float | None = 12.5
        self.conntrack = (1521, 65535)
        # 终端：mac -> {"ip", "interface"}；routed 是其中真正经本机转发的 IP
        self.arp: dict[str, dict[str, str]] = {}
        self.routed: set[str] = set()
        self.services: dict[str, dict[str, Any]] = {k: dict(v) for k, v in DEFAULT_SERVICES.items()}
        self.net_devices: dict[str, dict[str, Any]] = {k: dict(v) for k, v in DEFAULT_NET_DEVICES.items()}
        self.interfaces: list[dict[str, Any]] = [dict(i) for i in DEFAULT_INTERFACES]
        self.df = DEFAULT_DF
        self.assoc: dict[str, dict[str, Any]] = {}
        self.radios: dict[str, dict[str, Any]] = {}
        # wireless 配置：radio 段名 -> 段（.type 为 wifi-device）
        self.uci_wireless: dict[str, dict[str, Any]] = {}
        # 旧版 netifd 会在 network.wireless status 顶层混进 SSID 接口（config 里有 mode）
        self.wireless_extra: dict[str, dict[str, Any]] = {}
        # 出错注入
        self.fail: set[str] = set()
        self.exec_fail: set[tuple[str, ...]] = set()
        # uci.set 接受哪种参数写法（"values" 新版 / "option" 旧版）；None 表示都接受
        self.uci_set_accept: set[str] | None = None
        # 记录
        self.calls: list[tuple[Any, ...]] = []
        self.commits = 0
        self.reverts = 0
        self.rebooted = False
        self._pending: dict[str, str] = {}
        self._cpu_tick = 0

    # ------------------------------------------------------------ 记录与出错
    async def _gate(self, name: str) -> None:
        self.calls.append((name,))
        if name in self.fail:
            raise _api_error(name)

    def count(self, name: str) -> int:
        return sum(1 for c in self.calls if c[0] == name)

    # ------------------------------------------------------------ 系统档
    async def login(self) -> bool:
        self.calls.append(("login",))
        return True

    async def get_system_info(self) -> dict[str, Any]:
        await self._gate("get_system_info")
        return {
            "uptime": self.uptime,
            "load": [48512, 33280, 30848],
            "memory": {
                "total": 4122497024,
                "free": 2527703040,
                "shared": 47149056,
                "buffered": 72572928,
                "available": 3218628608,
                "cached": 698130432,
            },
            "swap": {"total": 0, "free": 0},
        }

    async def get_cpu_times(self) -> tuple[int, int]:
        await self._gate("get_cpu_times")
        self._cpu_tick += 1
        return (1000 * self._cpu_tick, 600 * self._cpu_tick)

    async def get_cpu_temperature(self) -> float | None:
        return self.cpu_temp

    async def get_wan_latency(self, target: str = "223.5.5.5") -> float | None:
        await self._gate("get_wan_latency")
        self.calls.append(("latency_target", target))
        return self.latency

    async def get_board(self) -> dict[str, Any]:
        return {
            "kernel": "6.12.112",
            "hostname": "iStoreOS",
            "system": "Intel(R) N150",
            "model": "QEMU Standard PC (Q35 + ICH9, 2009)",
            "board_name": "qemu-standard-pc-q35-ich9-2009",
            "release": dict(self.release),
        }

    async def get_router_mac(self) -> str:
        return self.mac

    # ------------------------------------------------------------ 接口档
    async def get_interfaces(self) -> list[dict[str, Any]]:
        await self._gate("get_interfaces")
        return [dict(i) for i in self.interfaces]

    async def get_network_devices(self) -> dict[str, dict[str, Any]]:
        await self._gate("get_network_devices")
        return {name: dict(st) for name, st in self.net_devices.items()}

    async def get_wifi_radios(self) -> dict[str, dict[str, Any]]:
        return {name: dict(info) for name, info in self.radios.items()}

    # ------------------------------------------------------------ 服务 / 终端档
    async def get_services(self) -> dict[str, dict[str, Any]]:
        await self._gate("get_services")
        return {name: dict(meta) for name, meta in self.services.items()}

    async def get_wifi_assoc(self) -> dict[str, dict[str, Any]]:
        return {mac: dict(info) for mac, info in self.assoc.items()}

    async def get_wireless(self) -> dict[str, Any]:
        status = {
            name: {"disabled": str(sec.get("disabled", "0")) == "1"}
            for name, sec in self.uci_wireless.items()
            if sec.get(".type") == "wifi-device"
        }
        status.update({k: dict(v) for k, v in self.wireless_extra.items()})
        return status

    # ------------------------------------------------------------ 最底层：exec / call
    async def read_file(self, path: str) -> str:
        return ""

    async def exec(self, command: str, *args: str) -> str:
        await self._gate("exec")
        key = (command, *args[:1])
        if any(key[: len(f)] == f for f in self.exec_fail):
            raise _api_error(f"exec {command}")
        self.calls.append(("exec", command, *args))
        if command == "/bin/df":
            return self.df
        if command == "/bin/cat":
            if args == ("/proc/net/arp",):
                return self.arp_text()
            if args[0].endswith("nf_conntrack_count"):
                return str(self.conntrack[0])
            if args[0].endswith("nf_conntrack_max"):
                return str(self.conntrack[1])
        if command == "/usr/bin/awk":
            return "".join(f"{ip}\n" for ip in sorted(self.routed))
        return ""

    async def call(self, obj: str, method: str, params: dict[str, Any] | None = None) -> Any:
        params = params or {}
        self.calls.append(("call", obj, method, params))
        if (obj, method) == ("uci", "get"):
            return {"values": {k: dict(v) for k, v in self.uci_wireless.items()}}
        if (obj, method) == ("uci", "set"):
            style = "values" if "values" in params else "option"
            if self.uci_set_accept is not None and style not in self.uci_set_accept:
                # rpcd 拒绝：ubus 状态码 4（PERMISSION_DENIED）
                raise IStoreOSApiError("uci.set 返回错误码 4")
            value = params.get("values", {}).get("disabled", params.get("value"))
            self._pending[params["section"]] = value
            return None
        if (obj, method) == ("uci", "commit"):
            for section, value in self._pending.items():
                self.uci_wireless[section]["disabled"] = value
            self._pending.clear()
            self.commits += 1
            return None
        if (obj, method) == ("uci", "revert"):
            self._pending.clear()
            self.reverts += 1
            return None
        if (obj, method) == ("system", "reboot"):
            self.rebooted = True
        return None

    async def manage_service(self, name: str, action: str) -> bool:
        self.calls.append(("manage_service", name, action))
        if name in self.services:
            self.services[name]["running"] = action != "stop"
        return True

    # ------------------------------------------------------------ 工具
    def add_client(self, mac: str, ip: str, *, routed: bool = True, dev: str = "br-lan") -> None:
        self.arp[mac] = {"ip": ip, "interface": dev}
        if routed:
            self.routed.add(ip)

    def arp_text(self) -> str:
        lines = ["IP address       HW type     Flags       IFace"]
        for mac, c in self.arp.items():
            lines.append(f"{c['ip']:<17}0x1         0x2         {mac}     *        {c['interface']}")
        return "\n".join(lines) + "\n"


def _api_error(what: str) -> IStoreOSConnectionError:
    """模拟「路由器连不上 / 请求超时」。

    用连接错误而不是 ubus 错误码：不少采集方法会吞掉 ubus 错误码并返回空数据，
    只有连接错误才会让整组采集失败——这正是要测的路径。
    """
    return IStoreOSConnectionError(f"{what} timed out")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """所有测试都允许加载 custom_components 下的集成。"""


@pytest.fixture(autouse=True)
def clock(hass, freezer) -> None:
    """把测试框架的假时钟挂到 hass.data 上，方便 tests/helpers.advance 拨快时间。"""
    hass.data[KEY_FREEZER] = freezer


@pytest.fixture(autouse=True)
def router(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRouter]:
    """把 IStoreOSApi 的采集方法换成一份可改的假路由器数据。"""
    fake = FakeRouter()
    for name in PATCHED:
        bound: Callable[..., Any] = getattr(fake, name)
        monkeypatch.setattr(IStoreOSApi, name, bound)
    yield fake
