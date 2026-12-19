<div align="center">

# iStoreOS Router

**A first-class Home Assistant integration for iStoreOS / OpenWrt routers**<br>
**iStoreOS 路由器 · Home Assistant 深度集成**

*Local-first · No cloud · No MQTT · No SSH · ubus JSON-RPC only*

[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![Version](https://img.shields.io/github/v/release/MarcPolaris/iStoreOS)](https://github.com/MarcPolaris/iStoreOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

English | [简体中文](README.md) · [Changelog](CHANGELOG.md)
</div>

---

Turn an iStoreOS router into a first-class Home Assistant device: clients actually routed through the box become device trackers, user-installed services become switches with restart buttons, and system / network / storage / service health becomes sensors grouped into sub-devices. Everything runs over the router's local ubus JSON-RPC — no cloud, no MQTT bridge, no SSH.

**Main router / side router switching**: pick the mode during setup, change it later in the options; entities are rebuilt accordingly. Side-router mode is the primary use case of this project.

## Contents

| Section | Content |
| :-- | :-- |
| [Architecture](#architecture) | Data flow from ubus to HA entities |
| [Highlights](#highlights) | What this integration does |
| [Supported environments](#supported-environments) | Tested setups and how to tell if yours works |
| [Entities](#entities) | Sensors · switches · buttons · device trackers |
| [Installation](#installation) | Marketplace or manual install |
| [Configuration](#configuration) | Connection parameters and options |
| [Automation examples](#automation-examples) | Ready-to-use YAML snippets |
| [How it works & caveats](#how-it-works--caveats) | conntrack heuristic, dual-tier polling, identity migration |
| [FAQ](#faq) | Common symptoms and fixes |
| [Debug logging](#debug-logging) | Enable debug |
| [Credits & disclaimer](#credits--disclaimer) | Non-official notice |

## Architecture

```mermaid
flowchart LR
R["iStoreOS router<br>rpcd / uhttpd-mod-ubus"] -->|"session/login + call"| A["api.py"]
A -->|"file.exec / awk pre-filter"| C["DataUpdateCoordinator<br>system & client tier cache"]
C --> S["Sensors"]
C --> W["Switches"]
C --> B["Buttons"]
C --> X["Binary sensors"]
C --> T["Client trackers"]
S --> HA["Home Assistant"]
W --> HA
B --> HA
X --> HA
T --> HA
```

> All traffic stays on the LAN. The integration talks to the router's own ubus interface — the same RPC channel used by the LuCI web UI. Large files such as conntrack / ARP are pre-filtered with `awk` on the router to bypass rpcd output limits.

## Highlights

| | |
| :--: | :--: |
| **🔀 Main / side router** | Pick the mode during setup, change it in options any time. Main mode adds WAN public IP, WAN online, wireless client count, Wi-Fi switch and per-radio channels; side mode focuses on LAN, services, storage and connection count. Mode-specific entities are cleaned up on switch. |
| **📍 Accurate presence** | By default only clients **actually forwarded by this box** are tracked (conntrack private-source → public-destination unicast). Devices that merely use local DNS/AGH are excluded, as is broadcast/multicast discovery noise. Optional: track all ARP devices. Tracker attributes include IP, MAC, interface and offline buffering; wireless clients also carry RSSI and TX/RX rates. |
| **🎛 Groups & dual intervals** | Five entity groups (System Overview / Interfaces / Storage / Services / Clients) can be toggled independently; disabled groups create no entities and are not polled. System and client tracking have separate scan intervals. |
| **🔕 VM friendly + bilingual names** | Data the box can't provide (no temperature source in a VM, no wireless hardware) gets no entity by default. Entity and device names follow the HA UI language (Chinese / English) while **entity IDs never change** — history and dashboards stay intact. |

## Supported environments

> **Scope**: iStoreOS / OpenWrt-style routers with `rpcd` and `uhttpd-mod-ubus` installed (both ship with iStoreOS by default) and a root account allowed to log in via ubus. Other models **need testing**.

| Environment | Status | Notes |
| :-- | :-- | :-- |
| iStoreOS x86 soft router | ✅ Tested | Both main-router and side-router modes verified |
| Home Assistant 2026.12 | ✅ Tested | Requires v1.4.5+; older versions fail setup on 2026.12 |
| OpenWrt derivatives | 🧪 Likely | Works if rpcd + uhttpd-mod-ubus are present and root can log in via ubus; features degrade to what the API returns |
| VM / no wireless hardware | ✅ Degrades | CPU temperature, radio channels, RSSI get no entity when unavailable (can be forced to show unavailable in options) |

> Simple test: if the router supports ubus `session/login` and `call`, it should work. Wireless features need `iwinfo`; temperature needs `thermal_zone` / `hwmon`. **Tested a different model? Please [open an issue](https://github.com/MarcPolaris/iStoreOS/issues).**

## Entities

Counts vary with mounts, interfaces, ticked services and online clients; the local test setup has 100 entities (75 sensors · 9 buttons · 8 switches · 3 binary sensors · 5 device trackers).

### Sensors

| Group | Entities |
| :-- | :-- |
| System Overview | Uptime, CPU usage, CPU temperature (when a source exists), load 1/5/15m, memory usage/total/available/buffers/shared, swap total/available, connections/limit, gateway latency, hostname, kernel, system, board model, firmware, online client count |
| Interface Monitor | Per-interface IP, link speed, RX/TX bytes (GB by default), RX/TX packets, RX/TX errors; in main-router mode one channel sensor per radio (bandwidth and other state in attributes) |
| Storage | Per-mount usage / total / used / free |
| Main-router only | WAN public IP, wireless client count |

### Switches

| Switch | Notes |
| :-- | :-- |
| Service switch (one per ticked service) | Picked from the router's live service list; actual list depends on the router |
| WiFi radio (main-router mode) | Turn the router's wireless on/off |

### Buttons

| Button | Action |
| :-- | :-- |
| Reboot device | Reboot the router |
| Restart \<service\> | One per ticked service |

### Binary sensors

| Entity | Notes |
| :-- | :-- |
| WAN online (main-router mode) | WAN connection state |
| Per-interface link | Link up / down for each interface |

### Device trackers (one per client)

`home` / `not_home`, with attributes `mac`, `ip`, `interface`, `buffered` (offline grace). Wireless clients also get `信号强度_dBm` (RSSI), `接收速率_Mbps`, `发送速率_Mbps`, `频段`, `已连接秒数` when the router returns iwinfo data.

- **Only routed clients by default**: ARP + DHCP alone would count devices that merely use local DNS; conntrack forwarding records are used instead.
- **Name priority**: when no hostname is available, clients are named by IP or MAC according to the option.
- **Offline grace**: a client stays `home` for a configurable number of minutes after its last traffic, avoiding roaming flapping.

## Installation

**Marketplace (recommended)**

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

Home Assistant 2026.11 replaced HACS with the built-in **Marketplace**. This repository is not in the default catalog, so add it by link:

1. **Settings → Marketplace → Add from link** (top right).
2. Paste `https://github.com/MarcPolaris/iStoreOS`. The content type is detected as **Integration**; pick it manually if the dialog asks.
3. Open the repository and select **Install**.
4. If Home Assistant asks for a restart, restart from the repair, then add the integration under **Settings → Devices & services**.

Already on HACS? Nothing to do — HACS content and custom repositories are migrated automatically when Home Assistant upgrades to 2026.11 or newer.

<details>
<summary>Home Assistant 2026.10 and older (HACS)</summary>

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/MarcPolaris/iStoreOS`, category **Integration**.
2. Search for **iStoreOS** and install it.
3. Restart Home Assistant.

</details>

**Manual**

Copy `custom_components/istoreos_router` into your HA `config/custom_components/` directory and restart. A manual install gets no update notifications.

> **Upgrading from older versions**: v1.4.4 moved device/entity unique IDs from IP to a stable MAC. The first start after upgrading migrates them automatically; `entity_id`s are unchanged. Back up `.storage/core.device_registry` and `.storage/core.entity_registry` first. On HA 2026.12, use **v1.4.5 or newer**.

#### Updating

The Marketplace creates an update entity for this repository. New versions show up under **Settings → Updates** together with their release notes; after updating an integration, restart Home Assistant to apply it.

#### Removing

Open the repository page in the Marketplace, select the three-dot menu → **Uninstall**. If the integration is still configured, remove its entry under **Settings → Devices & services** first, or use **Delete and uninstall**.

## Configuration

**Settings → Devices & services → Add integration → iStoreOS**

| Field | Default | Notes |
| :-- | :-- | :-- |
| Host | `192.168.2.2` | Router IP |
| Username | `root` | ubus login user |
| Password | — | Router admin password |
| Port | `80` | uhttpd port |
| Use HTTPS / Verify SSL | off / on | Enable if the router serves HTTPS |
| Router mode | Side router | Main / side; decides which entities exist |

**Router IP changed / credentials changed**: under **Settings → Devices & services → iStoreOS**, open the three-dot menu → **Reconfigure** and update the address, port, username or password. The connection is tested and the integration reloads automatically — no need to delete and re-add the entry; entities and history are preserved.

Then adjust these in the integration's **Configure** dialog:

| Option | Default | Notes |
| :-- | :-- | :-- |
| Router mode | Side router | Reloads the integration and rebuilds entities |
| Entity groups | All | Toggle each of the five groups; disabled groups remove their entities and stop polling |
| System/interface/storage/services interval | 15 s | Minimum 5 s |
| Client tracking interval | 15 s | Minimum 5 s |
| Service control | All | Pick services from the router's live list to get switches / buttons |
| Track all ARP devices | Off | Off = only clients actually routed through this box; on = everything in ARP |
| Offline grace period | 10 min | 0–1440 minutes |
| Hide unavailable sensors | On | On = no entity for unreadable data (VM); off = create entity and show unavailable |
| Client name priority | ipv4 | Use IP or MAC when no hostname is available |

> Entities hang off hub/sub-devices created per router mode. Since v1.4.4 the stable identifier is the router's MAC, so changing the IP no longer breaks history.

## Automation examples

Reboot the router nightly (using real entity IDs from the test setup):

```yaml
automation:
  - alias: "Router: nightly reboot"
    triggers:
      - trigger: time
        at: "03:00:00"
    actions:
      - action: button.press
        target:
          entity_id: button.xi_tong_gai_lan_zhong_qi_she_bei
```

Notify when the connection count is too high:

```yaml
automation:
  - alias: "Router: too many connections"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.xi_tong_gai_lan_lian_jie_shu
        above: 3000
    actions:
      - action: notify.persistent_notification
        data:
          message: >-
            Connection count is {{ states('sensor.xi_tong_gai_lan_lian_jie_shu') }}; check the router.
```

> Entity IDs depend on your device name and UI language. Check the real values under **Developer tools → States**.

## How it works & caveats

| Topic | Notes |
| :-- | :-- |
| **ubus only** | `session/login` obtains a session, then `call` invokes ubus objects. An expired session is re-established automatically; a changed router password triggers HA's re-auth flow. |
| **Presence heuristic** | A client counts as routed through this box only if conntrack shows a private-source → public-destination unicast forwarding record. No gateway table needed; works for both modes. Broadcast/multicast discovery is filtered. |
| **Dual-tier cache** | System/interface/storage/services and client tracking use separate intervals; groups not yet due reuse the previous result. Large conntrack output is pre-filtered with `awk` on the router. |
| **Mode differences** | WAN, WiFi switches and wireless associations are polled only in main-router mode; side-router mode focuses on LAN, services, disk, connections and client tracking. |
| **Hardware-dependent entities** | CPU temperature reads `thermal_zone` / `hwmon`, wireless reads `iwinfo`. Without those sources (e.g. a VM) no entity is created by default. |
| **Device identity** | Since v1.4.4 the unique ID uses the router's MAC; old IP-based IDs migrate on first start. External `entity_id`s are unchanged. |
| **Privacy** | All traffic stays on the LAN. Credentials are stored by Home Assistant only and never sent elsewhere. |

## FAQ

| Symptom | Cause | Fix |
| :-- | :-- | :-- |
| setup_error on HA 2026.12 | v1.4.4 and older used removed registry APIs / old constants | Upgrade to v1.4.5 |
| No CPU temperature / radio channel entity | VM or no wireless hardware; unavailable data gets no entity by default | Expected; turn off "Hide unavailable sensors" to see unavailable entities |
| Missing client trackers | Only clients actually routed through the box are tracked by default | DNS/AGH-only clients don't count; enable "Track all ARP devices" if needed |
| No service switches / buttons | Service not ticked | Integration → Configure → Service control, tick and save |
| Worried about history after an IP change | v1.4.4+ identifies the device by MAC | Upgrade to v1.4.4+; migration runs on first start |
| Entity names / options in English | HA UI language is English | Names are bilingual per UI language; entity IDs unchanged |
| Authentication failure | Router password changed or session expired | HA shows a re-auth prompt; enter the new username/password only |

## Debug logging

```yaml
logger:
  logs:
    custom_components.istoreos_router: debug
```

## Credits & disclaimer

- Bug reports and tested-model reports are welcome via [issues](https://github.com/MarcPolaris/iStoreOS/issues).
- This is an unofficial project, not affiliated with or endorsed by iStoreOS / OpenWrt. Trademarks belong to their respective owners; no official support is provided.
- Router APIs are undocumented and may change after firmware upgrades. Back up your router configuration; use at your own risk.

---

## License

[MIT](LICENSE)
