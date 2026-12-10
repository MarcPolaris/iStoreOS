# iStoreOS for Home Assistant

iStoreOS 专版集成，融合 `ha-openwrt` 的 ubus 通道、`homeassistant-openwrt-ubus` 的设备能力、`iStoreOS_Flow` 的 iStoreOS 特有采集。支持**主路由 / 旁路由**一键切换，界面按 iKuai 式**多子设备分组**展示。

## 特点

- **子设备分组**：一个集成分成「系统概览 / 网络接口 / 存储 / 系统管理 / 终端监控 / 代理」多个子设备，前端按中枢分组展示，不再一堆实体堆在一起。
- **主/旁路由切换**：集成里一个「运行模式」下拉框。主路由出 WAN 状态/公网 IP/无线客户端/WiFi 开关；旁路由出 LAN/IPTV 网口/代理/磁盘/连接数。
- **接入设备追踪**：基于路由器 ARP 表自动发现 LAN 客户端（`device_tracker`），支持自动追踪全部 / 离线宽限期，终端显示 IP、MAC、接口。
- **ubus 直连**：不用 SSH，走 rpcd 的 JSON-RPC。
- **服务开关**：OpenClash / PassWall / Docker / Samba / TTYD 等常用服务，不刷几百个系统服务。
- **iStoreOS 特有采集**：多挂载点磁盘容量、网口收发流量/包/错误、协商速率、代理状态、网关延迟。

## 安装

HACS 自定义仓库添加本仓库，搜索 `iStoreOS` 安装；或手动复制 `custom_components/istoreos_router` 到 HA 的 `custom_components/`。

路由器端需安装 `rpcd`、`uhttpd-mod-ubus`（iStoreOS 默认已装），root 账号可登录 ubus。

## 配置

添加集成，填路由器地址、用户名（默认 root）、密码、运行模式。

选项里可配：轮询间隔、运行模式、是否自动追踪所有 LAN 客户端、离线宽限期（分钟）。

## 子设备与实体

| 子设备 | 实体 |
|---|---|
| 系统概览（主设备） | 运行时间、负载 1/5/15m、内存占用/总量/可用、连接跟踪数/上限、运行模式选择、重启按钮；主路由额外有 WAN IP、WAN 在线、WiFi 开关 |
| 网络接口 Interface Monitor | 各网口 IP、协商速率、接收/发送流量、接收/发送包、收发错误、连接状态 |
| 存储 Storage | 各挂载点占用率/总容量/已用/可用 |
| 系统管理 Maintenance | 常用服务启停开关 |
| 终端监控 LAN clients | 在线终端数、各 LAN 客户端在线追踪器 |
| 代理 Proxy | 代理插件状态、网关延迟 |

切换运行模式后集成自动重载，实体按模式重建。

## English

iStoreOS-specific integration combining the ubus transport from `ha-openwrt`, device capabilities from `homeassistant-openwrt-ubus`, and iStoreOS-specific polling from `iStoreOS_Flow`. One-click switch between **main router** and **side router** modes, with iKuai-style **sub-device grouping** in the UI.

- Sub-devices: System Overview / Interface Monitor / Storage / Maintenance / LAN clients / Proxy.
- LAN client tracking via router ARP table (`device_tracker`), with auto-discovery and offline grace.
- Uses ubus JSON-RPC (rpcd), no SSH required; common service switches only.
- iStoreOS-specific sensors: per-mount disk capacity, per-interface traffic/packets/errors, link speed, proxy status, gateway latency.

Install via HACS custom repository or copy `custom_components/istoreos_router`. Requires `rpcd` + `uhttpd-mod-ubus` on the router (default on iStoreOS).
