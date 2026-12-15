<div align="center">

# iStoreOS 路由器

**iStoreOS 路由器 · Home Assistant 深度集成**<br>
**A first-class Home Assistant integration for iStoreOS / OpenWrt routers**

*本地优先 · 无云依赖 · 无需 SSH · 仅 ubus JSON-RPC*

[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![Version](https://img.shields.io/github/v/release/MarcPolaris/iStoreOS)](https://github.com/MarcPolaris/iStoreOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

**简体中文** | [English](README.en.md)
</div>

---

iStoreOS 路由器 Home Assistant 集成。支持**主路由 / 旁路由**一键切换，界面按**多子设备分组**展示。

## 特点

- **子设备分组**：一个集成分成「系统概览 / 网络接口 / 存储 / 服务 / 终端监控」多个子设备，前端按中枢分组展示，不再一堆实体堆在一起。
- **主/旁路由切换**：首次配置即选运行模式，之后也能在选项里改。主路由出 WAN 状态/公网 IP/无线客户端/WiFi 开关；旁路由出 LAN/IPTV 网口/服务/磁盘/连接数。
- **接入设备精准追踪**：`device_tracker` 不只看 ARP 表——默认只追踪**真正走旁路由**的设备（conntrack 里存在「私网→外网」转发记录，即网关指向本机）；只连本机 DNS/AGH 的设备不算。也可在选项里改为追踪所有 ARP 设备。
- **服务控制**：像 OpenWrt ubus 集成一样，配置界面勾选需要的服务（从路由器实时拉取完整服务列表，AdGuard Home / OpenClash / Lucky / SunPanel / DDNSTO / 易有云等都能勾），勾什么就出什么启停开关 + 重启按钮，另带「重启设备」。
- **常用传感器齐全**：运行时长、CPU 使用率、负载 1/5/15m、内存使用率/总量/可用/缓冲/共享、swap、连接数/上限、网关延迟、主机名、内核版本、主板型号、系统、固件版本。
- **ubus 直连**：不用 SSH，走 rpcd 的 JSON-RPC；conntrack/ARP 等特殊文件走 file.read/awk 预处理，绕开 rpcd 的输出限制。
- **iStoreOS 特有采集**：多挂载点磁盘容量、网口收发流量/包/错误、协商速率。

## 安装

**Marketplace（推荐）**

[![在 Marketplace 中打开](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

Home Assistant 2026.11 起，HACS 已被内置的 **Marketplace（应用市场）** 取代。本仓库不在默认目录中，需要按链接添加：

1. **设置 → Marketplace → 右上角「从链接添加」**。
2. 粘贴 `https://github.com/MarcPolaris/iStoreOS`。内容类型会自动识别为**集成**；如果弹窗要求选择，请手动选「集成」。
3. 打开仓库页面，点 **安装**。
4. 若 Home Assistant 提示需要重启，从「修复」里重启，再到**设置 → 设备与服务** 添加集成。

从 HACS 升级过来的用户无需任何操作——升级到 2026.11 或更新版本时，已安装内容和自定义仓库会自动迁移。

<details>
<summary>Home Assistant 2026.10 及更早（HACS）</summary>

1. HACS → 右上角 ⋮ → **自定义存储库** → 添加 `https://github.com/MarcPolaris/iStoreOS`，类别选**集成**。
2. 搜索 **iStoreOS** 并安装。
3. 重启 Home Assistant。

</details>

**手动安装**

把 `custom_components/istoreos_router` 复制到 HA 的 `config/custom_components/` 目录后重启。手动安装不会收到更新通知。

路由器端需安装 `rpcd`、`uhttpd-mod-ubus`（iStoreOS 默认已装），root 账号可登录 ubus。

#### 更新

Marketplace 会为本仓库创建一个 update 实体，新版本出现在**设置 → 更新**中并附带发布说明；更新集成后需重启 Home Assistant 生效。

#### 卸载

在 Marketplace 打开本仓库页面，右上角三点菜单 → **卸载**。若集成仍在配置中，先在 **设置 → 设备与服务**中删除该条目，或直接选「删除并卸载」。

## 配置

添加集成时填：路由器地址、用户名（默认 root）、密码、**运行模式**。

选项里可配：

| 配置项 | 说明 |
|---|---|
| 轮询间隔 | 秒，最小 5 |
| 运行模式 | 主路由 / 旁路由，切换后集成自动重载 |
| 服务控制 | 勾选哪些服务就出哪些开关/重启按钮 |
| 追踪所有 ARP 设备 | 关（默认）=只追踪走旁路由的设备；开=ARP 表全部追踪 |
| 离线宽限期 | 终端离线后保留 home 的分钟数，防漫游抖动 |

## 子设备与实体

| 子设备 | 实体 |
|---|---|
| 系统概览（主设备） | 运行时长、CPU 使用率、负载、内存明细、swap、连接数、网关延迟、主机名/内核/主板/固件信息、重启设备按钮；主路由额外有 WAN IP、WAN 在线、WiFi 开关 |
| 网络接口 Interface Monitor | 各网口 IP、协商速率、接收/发送流量、接收/发送包、收发错误、连接状态 |
| 存储 Storage | 各挂载点占用率/总容量/已用/可用 |
| 服务 Services | 勾选服务的启停开关 + 重启按钮 |
| 终端监控 LAN clients | 在线终端数、各接入设备的在线追踪器（IP/MAC/接口/是否走旁路由） |

切换运行模式后集成自动重载，实体按模式重建、主路由专属实体自动清理。

## English

iStoreOS Home Assistant integration with **main router** / **side router** mode switching and sub-device grouping in the UI.

- Sub-devices: System Overview / Interface Monitor / Storage / Services / LAN clients.
- **Accurate client tracking**: by default only devices actually routed through the side router (conntrack forwarding records) are tracked; ARP-only devices that merely use local DNS are excluded. Toggleable in options.
- Service control selectable in the options UI: pick services from the live list on the router (AdGuard Home, OpenClash, Lucky, ...), each with a switch and restart button.
- Rich system sensors: uptime, CPU usage, load, memory details, swap, connection count, gateway latency, hostname/kernel/board/firmware.
- Uses ubus JSON-RPC (rpcd), no SSH required. Install via HACS custom repository or copy `custom_components/istoreos_router`.
