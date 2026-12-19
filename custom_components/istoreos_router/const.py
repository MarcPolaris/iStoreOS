"""iStoreOS Router 集成常量。"""
from __future__ import annotations

import logging
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "istoreos_router"
LOGGER = logging.getLogger(__package__)

PLATFORMS: Final = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
]

# ---------------------------------------------------------------------------
# 配置项
# ---------------------------------------------------------------------------
CONF_HOST: Final = "host"
CONF_USERNAME: Final = "username"
CONF_PASSWORD: Final = "password"
CONF_PORT: Final = "port"
CONF_USE_SSL: Final = "use_ssl"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_UBUS_PATH: Final = "ubus_path"
DEFAULT_UBUS_PATH: Final = "/ubus"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_ROUTER_MODE: Final = "router_mode"
CONF_TRACKERS: Final = "trackers"              # 手动指定追踪的终端 {mac: {name}}
CONF_TRACK_ALL: Final = "track_all"            # 追踪所有 ARP 设备（默认只追踪真正走旁路由的）
CONF_OFFLINE_GRACE: Final = "offline_grace"    # 终端离线宽限（分钟）
CONF_LAN_DEVICES: Final = "lan_devices"        # LAN 接口白名单（逗号分隔），留空自动识别
CONF_ENABLED_SERVICES: Final = "enabled_services"  # 配置界面勾选的服务列表
CONF_ENABLED_GROUPS: Final = "enabled_groups"      # 启用的实体分组（列表）
CONF_SYSTEM_SCAN_INTERVAL: Final = "system_scan_interval"  # 系统/接口/存储/服务刷新间隔（秒）
CONF_CLIENTS_SCAN_INTERVAL: Final = "clients_scan_interval"  # 终端追踪刷新间隔（秒）
CONF_HIDE_UNAVAILABLE: Final = "hide_unavailable"  # 读不到的数据（VM 无温度源等）直接隐藏
CONF_NAME_PRIORITY: Final = "name_priority"        # 终端命名优先级 ipv4 / mac
CONF_LATENCY_TARGET: Final = "latency_target"      # 网关延迟的探测目标（IPv4）
CONF_EXCLUDE_INTERFACES: Final = "exclude_interfaces"  # 不建实体的网口（逗号分隔，支持 * 通配）

DEFAULT_USERNAME: Final = "root"
DEFAULT_PORT: Final = 80
DEFAULT_SCAN_INTERVAL: Final = 15
MIN_SCAN_INTERVAL: Final = 5
DEFAULT_TRACK_ALL: Final = False   # 默认只追踪真正走旁路由（conntrack 有转发记录）的设备
DEFAULT_OFFLINE_GRACE: Final = 10
DEFAULT_SYSTEM_SCAN_INTERVAL: Final = 15
DEFAULT_CLIENTS_SCAN_INTERVAL: Final = 15
DEFAULT_HIDE_UNAVAILABLE: Final = True
DEFAULT_NAME_PRIORITY: Final = "ipv4"
DEFAULT_LATENCY_TARGET: Final = "223.5.5.5"
# 默认不建实体的网口：回环与内核自带的虚拟设备，只有一排 0
HIDDEN_NET_DEVICES: Final = ("lo", "dheth*", "dummy*", "teql*", "bonding_masters")
NAME_PRIORITIES: Final = {
    "ipv4": "IP 地址",
    "mac": "MAC 地址",
}
NAME_PRIORITY_LABELS: Final = tuple(NAME_PRIORITIES.values())
NAME_PRIORITY_BY_LABEL: Final = {v: k for k, v in NAME_PRIORITIES.items()}

# ---------------------------------------------------------------------------
# 实体分组开关：勾哪些组就建哪些组实体，不勾的组连数据都不采集
# system 组实体挂主设备（系统概览），其余各组各有子设备
# ---------------------------------------------------------------------------
GROUP_SYSTEM: Final = "system"
GROUP_INTERFACES: Final = "interfaces"
GROUP_STORAGE: Final = "storage"
GROUP_SERVICES: Final = "services"
GROUP_CLIENTS: Final = "clients"
GROUP_LABELS: Final = {
    GROUP_SYSTEM: "系统概览（CPU/内存/连接数等）",
    GROUP_INTERFACES: "网络接口（网口 IP/速率/流量）",
    GROUP_STORAGE: "存储（磁盘占用）",
    GROUP_SERVICES: "服务（开关/重启按钮）",
    GROUP_CLIENTS: "终端监控（设备追踪）",
}
ALL_GROUPS: Final = tuple(GROUP_LABELS)

# ---------------------------------------------------------------------------
# 运行模式：主路由 / 旁路由
# 旁路由：无 WAN / 无无线，重点是 LAN、IPTV、代理、DHCP、连接数
# 主路由：有 WAN/PPPoE、无线，额外出 WAN 状态/公网 IP/无线客户端/WiFi 开关
# ---------------------------------------------------------------------------
MODE_MAIN: Final = "main"       # 主路由
MODE_SIDE: Final = "side"       # 旁路由（默认，用户当前部署）
ROUTER_MODES: Final = {
    MODE_MAIN: "主路由",
    MODE_SIDE: "旁路由",
}
ROUTER_MODE_LABELS: Final = tuple(ROUTER_MODES.values())
ROUTER_MODE_BY_LABEL: Final = {v: k for k, v in ROUTER_MODES.items()}
DEFAULT_ROUTER_MODE: Final = MODE_SIDE

# ---------------------------------------------------------------------------
# 服务开关白名单：用户点名的插件/常用服务（避免几百个服务实体爆炸）
# ---------------------------------------------------------------------------
# 服务默认勾选白名单（配置界面可自由增删，勾什么就出什么开关/重启按钮）
SERVICE_WHITELIST: Final = (
    "openclash",
    "passwall",
    "passwall2",
    "nikki",
    "adguardhome",
    "dockerd",
    "samba4",
    "ttyd",
    "miniupnpd",
    "rtp2httpd",
    "tvodweb",
    "iptv_sniffer",
    "ddnsto",
    "linkease",
    "dnsmasq",
    "firewall",
    "cron",
)

# 服务别名 -> 显示中文名（照 iStoreOS 管理界面/插件名，查不到时显示原名）
SERVICE_LABELS: Final = {
    "openclash": "OpenClash",
    "passwall": "PassWall",
    "passwall2": "PassWall 2",
    "nikki": "Nikki",
    "adguardhome": "AdGuard Home",
    "dockerd": "Docker",
    "docker": "Docker",
    "dockerman": "Dockerman JS",
    "samba4": "网络共享",
    "ttyd": "终端",
    "rpcd": "RPC 服务",
    "wpad": "无线认证",
    "miniupnpd": "UPnP IGD 和 PCP",
    "rtp2httpd": "rtp2httpd",
    "tvodweb": "IPTV Catchup",
    "iptv_sniffer": "IPTV Sniffer Web",
    "ddnsto": "DDNSTO 远程控制",
    "linkease": "易有云",
    "dnsmasq": "DNS / DHCP",
    "firewall": "防火墙",
    "cron": "计划任务",
    "lucky": "Lucky",
    "sunpanel": "SunPanel",
    "homebox": "Homebox",
    "oaf": "OAF 行为管理",
    "fastnet": "FastNet",
    "ddnsgo": "动态 DNS",
    "hd-idle": "硬盘休眠",
    "hd_idle": "硬盘休眠",
    "nut": "UPS 管理",
    "airconnect": "AirConnect",
    "etherwake": "网络唤醒",
    "catchup2httpd": "IPTV Catchup 回看",
}


# 英文界面用的服务名（中英对照；表里没有的原样输出）
SERVICE_LABELS_EN: Final = {
    "samba4": "Samba share",
    "ttyd": "Terminal",
    "rpcd": "RPC service",
    "wpad": "Wireless auth",
    "miniupnpd": "UPnP IGD & PCP",
    "ddnsto": "DDNSTO remote",
    "linkease": "LinkEase",
    "dnsmasq": "DNS / DHCP",
    "firewall": "Firewall",
    "cron": "Cron",
    "oaf": "OAF behavior control",
    "ddnsgo": "Dynamic DNS",
    "hd-idle": "Disk sleep",
    "hd_idle": "Disk sleep",
    "nut": "UPS management",
    "etherwake": "Wake-on-LAN",
    "catchup2httpd": "IPTV Catchup replay",
}


def service_label(name: str, english: bool = False) -> str:
    """查服务显示名：兼容连字符/下划线两种写法，查不到显示原名。"""
    table = SERVICE_LABELS_EN if english else SERVICE_LABELS
    low = name.lower()
    for cand in (low, low.replace("-", "_"), low.replace("_", "-")):
        if cand in table:
            return table[cand]
    return name


def norm_service(name: str) -> str:
    """服务名归一化（连字符/下划线等价），用于匹配白名单。"""
    return name.strip().lower().replace("-", "_")


def is_real_service(name: str) -> bool:
    """rc list 会把 /etc/init.d 里的备份文件/临时文件也列出来，过滤掉。

    合法服务名只有字母数字、连字符、下划线，不含点号。
    """
    return bool(name) and not name.startswith(".") and "." not in name


# 纯系统启动脚本，不给控制开关（没有让用户开关它们的需求）
SYSTEM_SERVICE_EXCLUDE: Final = frozenset(
    {
        "boot",
        "done",
        "log",
        "sysfixtime",
        "sysctl",
        "umount",
        "mount",
        "await_fstab",
        "fstab",
        "blockmount",
        "fix_luci_lang",
        "gpio_switch",
        "led",
        "cpufreq",
        "debug",
        "kmods",
        "kmods-unload",
        "boot",
    }
)

# 主路由专属实体的 unique_id 后缀（切回旁路由时需要清理，避免残留不可用实体）
MAIN_ONLY_UNIQUE_SUFFIXES: Final = ("wan_ip", "wifi_clients", "wifi_enable", "wan_online")

# 网口计数类传感器（entity.interface_uids 与 sensor.STAT_META 用同一份）
NET_STAT_KEYS: Final = (
    "rx_bytes",
    "tx_bytes",
    "rx_packets",
    "tx_packets",
    "rx_errors",
    "tx_errors",
)
