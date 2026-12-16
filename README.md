<div align="center">

# iStoreOS 路由器

**iStoreOS 路由器 · Home Assistant 深度集成**<br>
**A first-class Home Assistant integration for iStoreOS / OpenWrt routers**

*本地优先 · 无云依赖 · 无 MQTT · 无需 SSH · 仅 ubus JSON-RPC*

[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![Version](https://img.shields.io/github/v/release/MarcPolaris/iStoreOS)](https://github.com/MarcPolaris/iStoreOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

**简体中文** | [English](README.en.md) · [更新日志](CHANGELOG.md)
</div>

---

让一台 iStoreOS 路由器在 Home Assistant 里成为功能完备的设备：每个真正经过它的终端变成跟踪实体，勾选的服务变成开关与重启按钮，系统 / 网口 / 存储 / 服务状态变成传感器，并按子设备分组展示。全程走局域网的 ubus JSON-RPC，不经过云端，不搭 MQTT 桥，也不用 SSH。

**主路由 / 旁路由一键切换**：两种模式在首次配置时选择，之后可在集成选项里改，实体按模式重建。旁路由模式是本项目的主要使用场景。

## 目录

| 章节 | 内容 |
| :-- | :-- |
| [架构](#架构) | 从 ubus 到 HA 实体的数据流 |
| [亮点](#亮点) | 这个集成能做什么 |
| [适用范围与支持机型](#适用范围与支持机型) | 已实测环境及判断标准 |
| [实体清单](#实体清单) | 传感器 · 开关 · 按钮 · 设备跟踪 |
| [安装](#安装) | Marketplace 或手动安装 |
| [配置](#配置) | 连接参数与选项 |
| [自动化示例](#自动化示例) | 开箱即用的 YAML 片段 |
| [工作原理与注意事项](#工作原理与注意事项) | conntrack 判据、双档轮询、身份迁移 |
| [常见问题](#常见问题) | 常见现象与处理办法 |
| [调试日志](#调试日志) | 打开 debug |
| [致谢与免责](#致谢与免责) | 非官方声明 |

## 架构

```mermaid
flowchart LR
R["iStoreOS 路由器<br>rpcd / uhttpd-mod-ubus"] -->|"session/login + call"| A["api.py"]
A -->|"file.exec / awk 预处理"| C["DataUpdateCoordinator<br>系统与终端分档缓存"]
C --> S["传感器"]
C --> W["开关"]
C --> B["按钮"]
C --> X["二元传感器"]
C --> T["终端跟踪实体"]
S --> HA["Home Assistant"]
W --> HA
B --> HA
X --> HA
T --> HA
```

> 所有通信仅发生在局域网内；集成访问的是路由器自带的 ubus 接口，和 iStoreOS 的 LuCI 页面用的是同一套 RPC 通道。conntrack / ARP 等大文件在路由器上用 `awk` 先过滤，绕开 rpcd 的输出限制。

## 亮点

| | |
| :--: | :--: |
| **🔀 主 / 旁路由切换** | 首次配置选模式，选项里随时改。主路由多出 WAN 公网 IP、WAN 在线、无线客户端数、WiFi 开关与各 radio 信道；旁路由专注 LAN、服务、存储与连接数。切换后旧模式专属实体自动清理。 |
| **📍 靠谱的在网状态** | 默认只追踪**真正经过本机转发**的终端（conntrack 里存在私网→公网单播记录），只连本机 DNS/AGH 的不算；广播/组播发现流量也过滤。可切换为追踪全部 ARP 设备。追踪器属性含 IP、MAC、接口、是否缓冲离线，无线终端另有信号强度与收发速率。 |
| **🎛 分组与双档刷新** | 系统概览 / 网络接口 / 存储 / 服务 / 终端监控五组可分别开关，关掉的组不建实体也不采集；系统与终端两档刷新间隔独立设置。 |
| **🔕 虚拟机友好 + 双语名** | 读不到的数据（VM 无温度源、无无线硬件）默认直接不出实体；实体名与设备名按 HA 界面语言显示中英文，**实体 ID 不变**，历史曲线和仪表盘不受影响。 |

## 适用范围与支持机型

> **适用范围**：本集成面向 iStoreOS / OpenWrt 类路由器，要求装好 `rpcd` 与 `uhttpd-mod-ubus`（iStoreOS 默认已装），root 账号可通过 ubus 登录。其它机型**需自行测试**。

| 环境 | 状态 | 说明 |
| :-- | :-- | :-- |
| iStoreOS x86 软路由 | ✅ 已实测 | 主路由 / 旁路由两种模式均验证 |
| Home Assistant 2026.12 | ✅ 已实测 | 需 v1.4.5 及以上；旧版在 2026.12 下会 setup_error |
| OpenWrt 派生系统 | 🧪 理论支持 | 有 rpcd + uhttpd-mod-ubus、root 可登录 ubus 即可，功能按接口实际返回降级 |
| 虚拟机 / 无无线硬件 | ✅ 自动降级 | CPU 温度、无线信道、RSSI 等读不到就不出实体（可在选项里强制显示不可用） |

> 判断标准很简单：路由器能跑 ubus `session/login` 与 `call`，基本就能用。无线相关功能依赖 `iwinfo`，温度依赖 `thermal_zone` / `hwmon`，没有就不显示。**测过可用欢迎[提 issue](https://github.com/MarcPolaris/iStoreOS/issues)告诉我型号。**

## 实体清单

实体数量随挂载点、网口、勾选服务和在线终端动态变化；本机实测 100 个（传感器 75 · 按钮 9 · 开关 8 · 二元传感器 3 · 终端跟踪 5）。

### 传感器

| 分组 | 实体 |
| :-- | :-- |
| 系统概览 | 运行时长、CPU 使用率、CPU 温度（有温度源才有）、负载 1/5/15m、内存使用率/总量/可用/缓冲/共享、交换空间总量/可用、连接数/上限、网关延迟、主机名、内核版本、系统、主板型号、固件版本、在线终端数 |
| 网络接口 | 各网口 IP、协商速率、接收/发送流量（默认 GB）、接收/发送包、收发错误；主路由模式下每个 radio 一个信道传感器（频宽等状态进属性） |
| 存储 | 各挂载点占用率 / 总容量 / 已用 / 可用 |
| 主路由专属 | WAN 公网 IP、无线客户端数 |

### 开关

| 开关 | 说明 |
| :-- | :-- |
| 服务开关（每项勾选的服务一个） | 从路由器实时服务列表勾选；实际列表以路由器为准 |
| WiFi 无线（主路由模式） | 打开 / 关闭路由器无线 |

### 按钮

| 按钮 | 动作 |
| :-- | :-- |
| 重启设备 | 重启路由器 |
| 重启 \<服务名\> | 每项勾选的服务一个重启按钮 |

### 二元传感器

| 实体 | 说明 |
| :-- | :-- |
| WAN 在线（主路由模式） | WAN 连接状态 |
| 各网口连接 | 对应网口的 link up / down |

### 设备跟踪（每个终端一个）

`在家` / `离家`，属性含 `mac`、`ip`、`interface`、`buffered`（离线缓冲）；无线终端另有 `信号强度_dBm`、`接收速率_Mbps`、`发送速率_Mbps`、`频段`、`已连接秒数`（接口有数据时才出现）。

- **默认只追踪走本机的终端**：只看 ARP + DHCP 会把只连 DNS 的设备也算进来；这里用 conntrack 转发记录判断，避免误报。
- **命名优先级**：终端没有主机名时按选项设置用 IP 或 MAC 命名，可改。
- **离线宽限期**：终端离线后保留 `home` 若干分钟，防漫游抖动；时间可设。

## 安装

**Marketplace（推荐）**

[![在 Marketplace 中打开](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/badges/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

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

> **从旧版升级**：v1.4.4 把设备/实体唯一标识从 IP 迁到 MAC，升级后首次启动自动迁移，`entity_id` 不变；建议先备份 `.storage/core.device_registry` 与 `.storage/core.entity_registry`。在 HA 2026.12 上请使用 **v1.4.5 及以上**。

#### 更新

Marketplace 会为本仓库创建一个 update 实体，新版本出现在**设置 → 更新**中并附带发布说明；更新集成后需重启 Home Assistant 生效。

#### 卸载

在 Marketplace 打开本仓库页面，右上角三点菜单 → **卸载**。若集成仍在配置中，先在 **设置 → 设备与服务**中删除该条目，或直接选「删除并卸载」。

## 配置

**设置 → 设备与服务 → 添加集成 → iStoreOS**

| 配置项 | 默认值 | 说明 |
| :-- | :-- | :-- |
| 路由器地址 | `192.168.2.2` | 路由器 IP |
| 用户名 | `root` | ubus 登录用户名 |
| 密码 | — | 路由器管理密码 |
| 端口 | `80` | uhttpd 端口 |
| 使用 HTTPS / 验证证书 | 关 / 开 | 路由器启用 HTTPS 时勾选 |
| 运行模式 | 旁路由 | 主路由 / 旁路由，决定出哪些实体 |

**路由器换了 IP / 改了账号密码**：在 **设置 → 设备与服务 → iStoreOS** 的三竖点菜单选 **重新配置**，改地址、端口、账号、密码即可，保存后自动测试连接并重载；不用删除条目重新添加，实体和历史不丢。

配置完成后可在集成的 **配置** 中调整：

| 选项 | 默认值 | 说明 |
| :-- | :-- | :-- |
| 运行模式 | 旁路由 | 切换后集成自动重载，实体按模式重建 |
| 实体分组 | 全选 | 五组分别开关；取消勾选的组会删除实体并停止采集 |
| 系统/接口/存储/服务刷新间隔 | 15 秒 | 最小 5 秒 |
| 终端追踪刷新间隔 | 15 秒 | 最小 5 秒 |
| 服务控制 | 全选 | 按路由器实时列表勾选要出开关/按钮的服务 |
| 追踪所有 ARP 设备 | 关 | 关 = 只追踪真正走本机的终端；开 = ARP 表全部追踪 |
| 离线宽限期 | 10 分钟 | 0–1440 分钟 |
| 隐藏读不到数据的传感器 | 开 | 开 = 读不到就不建实体（VM 场景）；关 = 强制建实体显示不可用 |
| 终端命名优先级 | ipv4 | 拿不到主机名时用 IP 或 MAC 命名 |

> 所有实体挂在按运行模式创建的中枢设备/子设备下；v1.4.4 起设备唯一标识用网口 MAC，换 IP 不再丢历史。

## 自动化示例

每晚 3 点重启路由器（下面用本机实测实体 ID 举例）：

```yaml
automation:
  - alias: "路由器：每天凌晨重启"
    triggers:
      - trigger: time
        at: "03:00:00"
    actions:
      - action: button.press
        target:
          entity_id: button.xi_tong_gai_lan_zhong_qi_she_bei
```

连接数过高时提醒：

```yaml
automation:
  - alias: "路由器：连接数过多"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.xi_tong_gai_lan_lian_jie_shu
        above: 3000
    actions:
      - action: notify.persistent_notification
        data:
          message: >-
            当前连接数 {{ states('sensor.xi_tong_gai_lan_lian_jie_shu') }}，请检查路由器。
```

> 实体 ID 取决于你的设备名称与界面语言，请到 **开发者工具 → 状态** 里核对真实值。

## 工作原理与注意事项

| 主题 | 说明 |
| :-- | :-- |
| **ubus 直连** | `session/login` 换 session，再 `call` 各 ubus 对象；session 过期自动重登。路由器改密码后 HA 会弹出重新认证。 |
| **精准追踪判据** | conntrack 里存在「私网 → 公网」单播转发记录才算走本机；不依赖网关配置表，旁路由/主路由通用。广播、组播发现流量过滤。 |
| **双档缓存** | 系统/接口/存储/服务与终端追踪分两个刷新间隔；未到时间的分组复用上次结果。conntrack 等大文件在路由器上用 `awk` 预过滤。 |
| **主/旁路由差异** | 主路由模式才采 WAN、WiFi 开关与无线关联；旁路由模式专注 LAN、服务、磁盘、连接数与终端追踪。 |
| **硬件相关实体** | CPU 温度读 `thermal_zone` / `hwmon`，无线读 `iwinfo`；虚拟机没有这些源时默认不出实体，避免一排 unknown。 |
| **设备身份** | v1.4.4 起唯一标识用网口 MAC，首次启动自动迁移旧 IP 标识；外部 `entity_id` 不变。 |
| **隐私** | 所有通信仅发生在局域网内。凭据只由 Home Assistant 存储，不发送到其它地方。 |

## 常见问题

| 现象 | 原因 | 处理 |
| :-- | :-- | :-- |
| 集成显示 setup_error（HA 2026.12） | v1.4.4 及更早版本用了已删除的注册表 API / 旧常量 | 升级到 v1.4.5 |
| 没有 CPU 温度 / 无线信道实体 | 虚拟机或无无线硬件，读不到数据默认不建实体 | 属正常；想看到 unknown 就关掉「隐藏读不到数据的传感器」 |
| 终端跟踪少了设备 | 默认只追踪真正经过本机的终端 | 只连本机 DNS/AGH 的不算；需要全量就打开「追踪所有 ARP 设备」 |
| 服务开关/按钮没出现 | 服务没在选项里勾选 | 集成 → 配置 → 服务控制，勾选后自动重载 |
| 换 IP 后担心历史断档 | v1.4.4 已把唯一标识改为 MAC | 升级到 v1.4.4+，首次启动自动迁移 |
| 实体显示英文名 / 选项是英文 | HA 界面语言为英文 | 实体名与设备名中英双语，按界面语言显示；实体 ID 不变 |
| 登录报认证失败 | 路由器密码改过或 session 过期 | HA 会弹出重新认证，只填新用户名密码即可 |

## 调试日志

```yaml
logger:
  logs:
    custom_components.istoreos_router: debug
```

## 致谢与免责

- 欢迎通过 [issue](https://github.com/MarcPolaris/iStoreOS/issues) 反馈实测机型与问题。
- 本项目为非官方项目，与 iStoreOS / OpenWrt 官方无关，也未获其背书；商标归各自所有者所有，不提供官方支持。
- 路由器接口未公开，系统升级后可能失效；请自行备份路由器配置，使用风险自负。

---

## 许可

[MIT](LICENSE)
