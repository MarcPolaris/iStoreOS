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
    Platform.SELECT,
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
CONF_TRACK_ALL: Final = "track_all"            # 自动追踪 ARP 表里所有 LAN 客户端
CONF_OFFLINE_GRACE: Final = "offline_grace"    # 终端离线宽限（分钟）
CONF_LAN_DEVICES: Final = "lan_devices"        # LAN 接口白名单（逗号分隔），留空自动识别

DEFAULT_USERNAME: Final = "root"
DEFAULT_PORT: Final = 80
DEFAULT_SCAN_INTERVAL: Final = 15
MIN_SCAN_INTERVAL: Final = 5
DEFAULT_TRACK_ALL: Final = True
DEFAULT_OFFLINE_GRACE: Final = 10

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
SERVICE_WHITELIST: Final = (
    "openclash",
    "passwall",
    "passwall2",
    "nikki",
    "adguardhome",
    "dockerd",
    "samba4",
    "ttyd",
    "rpcd",
    "wpad",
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

# 服务别名 -> 显示中文名（照 iStoreOS 管理界面/插件名）
SERVICE_LABELS: Final = {
    "openclash": "OpenClash",
    "passwall": "PassWall",
    "passwall2": "PassWall 2",
    "nikki": "Nikki",
    "adguardhome": "AdGuard Home",
    "dockerd": "Docker",
    "samba4": "Samba 文件共享",
    "ttyd": "TTYD 终端",
    "rpcd": "RPC 服务",
    "wpad": "无线认证",
    "miniupnpd": "UPnP",
    "rtp2httpd": "RTP2HTTPD",
    "tvodweb": "TVOD",
    "iptv_sniffer": "IPTV 嗅探",
    "ddnsto": "DDNSTO",
    "linkease": "联想极空间",
    "dnsmasq": "DNS / DHCP",
    "firewall": "防火墙",
    "cron": "计划任务",
}

# 代理进程检测关键字（iStoreOS_Flow 采集思路）
PROXY_PROCESS_KEYS: Final = ("clash", "passwall", "nikki", "sing-box", "xray")

# 主路由专属实体的 unique_id 后缀（切回旁路由时需要清理，避免残留不可用实体）
MAIN_ONLY_UNIQUE_SUFFIXES: Final = ("wan_ip", "wifi_clients", "wifi_enable")

# 属性 key
ATTR_LAST_UPDATE: Final = "last_update"
