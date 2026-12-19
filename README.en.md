<div align="center">

<a id="istoreos-router"></a>
# iStoreOS Router

*LAN ubus direct · No cloud · No MQTT · No SSH · No firmware modification*

[![Release](https://img.shields.io/github/v/release/MarcPolaris/iStoreOS?style=for-the-badge&logo=github&color=41BDF5)](https://github.com/MarcPolaris/iStoreOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue?style=for-the-badge)](LICENSE)
[![Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5?style=for-the-badge)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-41BDF5.svg?style=for-the-badge)](https://www.home-assistant.io/)
[![Stars](https://img.shields.io/github/stars/MarcPolaris/iStoreOS?style=for-the-badge&color=FFD700)](https://github.com/MarcPolaris/iStoreOS/stargazers)

[![LAN-direct architecture](https://img.shields.io/badge/Architecture-ubus%20direct-success?style=flat-square)](#how-it-works)
[![5 platforms, ~100 entities](https://img.shields.io/badge/Entities-5%20platforms%20%C2%B7%20~100-41BDF5?style=flat-square)](#entities)
[![Main / side router](https://img.shields.io/badge/Mode-main%20%2F%20side%20router-7B68EE?style=flat-square)](#supported-models)
[![EN / 中文](https://img.shields.io/badge/Language-English%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-D29922?style=flat-square)](README.md)

[Quick start](#quick-start) · [Highlights](#highlights) · [How it works](#how-it-works) · [Supported models](#supported-models) · [Installation](#installation) · [Configuration](#configuration) · [Entities](#entities) · [Automation examples](#automation-examples) · [Troubleshooting](#troubleshooting) · [Feedback](#feedback)

**English** | [简体中文](README.md)

</div>

> **Scope**: this integration targets iStoreOS / OpenWrt-style routers over the router's own ubus JSON-RPC. It needs `rpcd` and `uhttpd-mod-ubus` installed (both ship with iStoreOS by default) and a root account allowed to log in via ubus. Verified environments are listed below; other models need your own testing.

---

<a id="quick-start"></a>
## 🚀 Quick start

Three steps: **add repository → install integration → add device**

1. **Add repository**: Settings → Marketplace → **Add from link** (top right) → paste `https://github.com/MarcPolaris/iStoreOS`, content type **Integration**.
2. **Install**: open the repository page and select **Install**; if prompted to restart, restart from **Repairs**.
3. **Add integration**: Settings → Devices & services → Add integration → search **iStoreOS** → enter the router address, username `root`, admin password, and pick main-router or side-router mode.

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

<a id="highlights"></a>
## ✨ Highlights

| Capability | Details |
| :-- | :-- |
| 🔀 **Main / side router** | Pick the mode during setup, change it in options any time. Main mode adds WAN public IP, WAN online, wireless client count, Wi-Fi switch and per-radio channels; side mode focuses on LAN, services, storage and connection count. Mode-specific entities are cleaned up on switch. |
| 📍 **Reliable presence** | By default only clients **actually forwarded by this box** are tracked (conntrack private-source → public-destination unicast). Devices that merely use local DNS/AGH are excluded, as is broadcast/multicast discovery noise. Optional: track all ARP devices. Tracker attributes include IP, MAC, interface and offline buffering; wireless clients also carry RSSI and TX/RX rates. |
| 🎛 **Groups & dual intervals** | Five entity groups (System Overview / Interfaces / Storage / Services / Clients) can be toggled independently; disabled groups create no entities and are not polled. System and client tracking have separate scan intervals. |
| 🎚 **Service switches & restart buttons** | Picked from the router's live service list; one switch and one restart button per ticked service. No entity is invented for data the router cannot provide. |
| 🔕 **VM friendly + bilingual names** | Data the box can't provide (no temperature source in a VM, no wireless hardware) gets no entity by default. Entity and device names follow the HA UI language (Chinese / English) while **entity IDs never change** — history and dashboards stay intact. |
| 🔄 **IP change needs no re-adding** | After changing the IP or credentials, use *Reconfigure* in the entry's three-dot menu; entities, history and automations are preserved. |
| 🌍 **Multilingual** | English, 简体中文. |

**Entity platforms**: sensor · binary_sensor · switch · button · device_tracker

<a id="how-it-works"></a>
<a id="architecture"></a>
## 🔌 How it works

| Setup | Connection | Runtime |
| :-- | :-- | :-- |
| 1. Enter the router address, root username and admin password<br>2. Pick main-router or side-router mode, which decides which entities exist | 1. `session/login` obtains `ubus_rpc_session`, then `call` invokes ubus objects<br>2. Large conntrack / disk output is pre-filtered with `awk` on the router via `file.exec`<br>3. Expired sessions re-login automatically; a password change is handled by HA's re-auth flow | 1. System / interfaces / storage / services and client tracking run on two intervals<br>2. Clients count as routed only when conntrack shows a forwarding record<br>3. All traffic stays on the LAN |

```mermaid
flowchart LR
    R["iStoreOS / OpenWrt router<br>rpcd · uhttpd-mod-ubus"] -->|"session/login + call"| A["api.py"]
    A -->|"file.exec / awk pre-filter"| D["DataUpdateCoordinator<br>system & client dual-tier cache"]
    D --> S["Sensors"]
    D --> W["Switches"]
    D --> B["Buttons"]
    D --> X["Binary sensors"]
    D --> T["Client trackers"]
    S --> HA["Home Assistant"]
    W --> HA
    B --> HA
    X --> HA
    T --> HA
    style R fill:#e8f4fd,stroke:#41BDF5
    style A fill:#e8f4fd,stroke:#41BDF5
    style D fill:#e8f4fd,stroke:#41BDF5
    style HA fill:#e8f4fd,stroke:#41BDF5
```

> The integration talks to the router's own ubus interface — the same RPC channel used by the LuCI web UI. No SSH and no firmware changes are needed.

**Details and caveats**

| Topic | Behaviour |
| :-- | :-- |
| **ubus only** | `session/login` obtains a session, then `call` invokes ubus objects. An expired session re-logs in automatically; a changed router password triggers HA's re-auth flow. |
| **Presence heuristic** | A client counts as routed through this box only if conntrack shows a private-source → public-destination unicast forwarding record. No gateway table needed; works for both modes. Broadcast/multicast discovery is filtered. |
| **Dual-tier cache** | System / interfaces / storage / services and client tracking use separate intervals; groups not yet due reuse the previous result. Large conntrack output is pre-filtered with `awk` on the router to bypass rpcd output limits. |
| **Mode differences** | WAN, Wi-Fi switches and wireless associations are polled only in main-router mode; side-router mode focuses on LAN, services, disk, connections and client tracking. |
| **Hardware-dependent entities** | CPU temperature reads `thermal_zone` / `hwmon`, wireless reads `iwinfo`. Without those sources (e.g. a VM) no entity is created by default; entities can be forced to show as unavailable in options. |
| **Device identity** | Since v1.4.4 the unique ID uses the router's MAC; old IP-based IDs migrate on first start. External `entity_id`s are unchanged. |
| **Privacy** | All traffic stays on the LAN. Credentials are stored by Home Assistant only and are never sent elsewhere. |

<a id="supported-models"></a>
## 📊 Supported models

**✅ Verified**

| Environment | Status | Notes |
| :-- | :-- | :-- |
| iStoreOS x86 soft router | ✅ Tested | Both main-router and side-router modes verified |
| Home Assistant 2026.12 | ✅ Tested | Requires v1.4.5+; older versions fail setup on 2026.12 |
| VM / no wireless hardware | ✅ Degrades | CPU temperature, radio channels and RSSI get no entity when unavailable (can be forced to show unavailable in options) |

**🧪 Expected to work, unverified**: OpenWrt and derivatives — works if `rpcd` + `uhttpd-mod-ubus` are present and root can log in via ubus; features degrade to whatever the API returns.

> Rule of thumb: if the router supports ubus `session/login` and `call`, it should work. Wireless features need `iwinfo`; temperature needs `thermal_zone` / `hwmon`. **Tested a different model? Please [open an issue](https://github.com/MarcPolaris/iStoreOS/issues).**

<a id="installation"></a>
## 📦 Installation

**Requirements**: Home Assistant ≥ 2025.1

**Marketplace (recommended, 2026.11 and newer)**

Home Assistant 2026.11 replaced HACS with the built-in **Marketplace**. This repository is not in the default catalog, so add it by link:

1. **Settings → Marketplace → Add from link** (top right).
2. Paste `https://github.com/MarcPolaris/iStoreOS`, content type **Integration**.
3. Open the repository page and select **Install**.
4. If a restart is required, restart from **Repairs**, then add the integration under **Settings → Devices & services**.

Already on HACS? Nothing to do — HACS content and custom repositories migrate automatically when upgrading to 2026.11 or newer.

<details>
<summary>Home Assistant 2026.10 and older (HACS)</summary>

1. HACS → top-right ⋮ → **Custom repositories** → add `https://github.com/MarcPolaris/iStoreOS`, category **Integration**.
2. Search for **iStoreOS** and install it.
3. Restart Home Assistant.

</details>

**Manual**: copy `custom_components/istoreos_router` into your HA `config/custom_components/` directory and restart. A manual install gets no update notifications.

> **Upgrading from older versions**: v1.4.4 moved device/entity unique IDs from IP to a stable MAC. The first start after upgrading migrates them automatically; `entity_id`s are unchanged. Back up `.storage/core.device_registry` and `.storage/core.entity_registry` first. On HA 2026.12, use **v1.4.5 or newer**.

<a id="configuration"></a>
## ⚙️ Configuration

**Add integration**: Settings → Devices & services → Add integration → iStoreOS

| Field | Default | Description |
| :-- | :-- | :-- |
| Host | `192.168.2.2` | Router IP |
| Username | `root` | ubus login user |
| Password | — | Router admin password |
| Port | `80` | uhttpd port |
| Use HTTPS / Verify SSL | off / on | Enable if the router serves HTTPS |
| Router mode | Side router | Main / side; decides which entities exist |

**Entry three-dot menu → Reconfigure**: change the address, port or credentials here after an IP change or password update. The connection is tested and the integration reloads automatically — no need to delete and re-add the entry; entities and history are preserved.

After setup, open **Configure** on the integration to tune:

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
| Always-tracked clients | empty | One per line: `MAC=name` or just the MAC. Tracked whenever online, named as given |
| Gateway latency target | `223.5.5.5` | ping target; IPv4 addresses only |
| Hidden network devices | empty | Comma separated, `*` wildcard. Loopback, `dheth0`, `dummy0` etc. are hidden by default |
| LAN interfaces for client scan | auto | Comma separated; leave empty for auto detection |

> Entities hang off hub/sub-devices created per router mode. Since v1.4.4 the stable identifier is the router's MAC, so changing the IP no longer breaks history.

<a id="entities"></a>
## 🔍 Entities

Counts vary with mounts, interfaces, ticked services and online clients; the local test setup has 100 entities (75 sensors · 9 buttons · 8 switches · 3 binary sensors · 5 device trackers).

**Sensors**

| Group | Entities |
| :-- | :-- |
| System Overview | Uptime, CPU usage, CPU temperature (when a source exists), load 1/5/15m, memory usage/total/available/buffers/shared, swap total/available, connections/limit, gateway latency, hostname, kernel, system, board model, firmware, online client count |
| Interface Monitor | Per-interface IP, link speed, RX/TX bytes (GB by default), RX/TX packets, RX/TX errors; in main-router mode one channel sensor per radio (bandwidth and other state in attributes) |
| Storage | Per-mount usage / total / used / free |
| Main-router only | WAN public IP, wireless client count |

**Switches**

| Switch | Notes |
| :-- | :-- |
| Service switch (one per ticked service) | Picked from the router's live service list; actual list depends on the router |
| Wi-Fi radio (main-router mode) | Turn the router's wireless on/off |

**Buttons**: reboot device (restart the router) · restart \<service\> (one per ticked service).

**Binary sensors**: WAN online (main-router mode) · per-interface link (up / down).

**Device trackers (one per client)**: `home` / `not_home`, with attributes `mac`, `ip`, `interface`, `buffered` (in the offline grace period). Wireless clients also get `rssi`, `rx_rate`, `tx_rate`, `band`, `connected_time` when the router returns iwinfo data. Attribute names are translated in the UI (IP address, interface, signal strength, …).

- **Only routed clients by default**: ARP + DHCP alone would count devices that merely use local DNS; conntrack forwarding records are used instead.
- **Name priority**: when no hostname is available, clients are named by IP or MAC according to the option.
- **Offline grace**: once a client stops being routed through this box it stays `home` (attribute `buffered` = true) for a configurable number of minutes, avoiding roaming flapping; only then does it turn `not_home`.
- **Trackers are no longer deleted**: a tracker that goes away is kept and shows `not_home`, and returns to `home` when the client is back — custom names, areas and history are preserved. Entities are removed only when the *LAN clients* group is disabled.

<a id="automation-examples"></a>
## 🤖 Automation examples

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

<a id="troubleshooting"></a>
## 🩺 Troubleshooting

Logs use the `custom_components.istoreos_router` prefix. To enable debug logging:

```yaml
logger:
  logs:
    custom_components.istoreos_router: debug
```

| Symptom | Cause | Fix |
| :-- | :-- | :-- |
| setup_error on HA 2026.12 | v1.4.4 and older used removed registry APIs / old constants | Upgrade to v1.4.5 |
| No CPU temperature / radio channel entity | VM or no wireless hardware; unavailable data gets no entity by default | Expected; turn off "Hide unavailable sensors" to see unavailable entities |
| Missing client trackers | Only clients actually routed through the box are tracked by default | DNS/AGH-only clients don't count; enable "Track all ARP devices" if needed |
| No service switches / buttons | Service not ticked | Integration → Configure → Service control, tick and save |
| Worried about history after an IP change | v1.4.4+ identifies the device by MAC | Upgrade to v1.4.4+; migration runs on first start |
| Entity names / options in English | HA UI language is English | Names are bilingual per UI language; entity IDs unchanged |
| Authentication failure | Router password changed or session expired | HA shows a re-auth prompt; enter the new username/password only |

<details>
<summary>Protocol notes (for developers)</summary>

1. `POST /ubus` uses JSON-RPC with `method=call` and `params=["session/login", ...]` to obtain `ubus_rpc_session`.
2. Later `call` requests carry the session to invoke `system`, `network.interface`, `iwinfo`, `file` and other ubus objects.
3. Large output (conntrack, disks, ARP) is pre-filtered with `awk` on the router via `file.exec`; commands must use ACL-authorized full paths.
4. CPU temperature is read from `thermal_zone` under `/sys/class/thermal`, falling back to `/sys/class/hwmon`; wireless data comes from `iwinfo devices` / `info` / `assoclist`.
5. Expired sessions re-login automatically; a password change triggers Home Assistant's re-auth flow.

</details>

<a id="docs-and-updates"></a>
## 📚 Docs and updates

- [Changelog](CHANGELOG.md)
- Marketplace / HACS creates an update entity for this repository: new versions appear under **Settings → Update** with release notes. Restart Home Assistant after updating.
- To uninstall: open the repository page in Marketplace, three-dot menu (top right) → **Uninstall**. If the integration is still configured, delete the entry under **Settings → Devices & services** first, or choose "Delete and uninstall".

<a id="feedback"></a>
## 💬 Feedback

- 🐛 **Bugs / new models**: [open an issue](https://github.com/MarcPolaris/iStoreOS/issues)
- ⭐ **Like it**: give it a Star so more people find it

<a id="credits-and-disclaimer"></a>
## 🙏 Credits & disclaimer

- Bug reports and tested-model reports are welcome via [issues](https://github.com/MarcPolaris/iStoreOS/issues).
- Unofficial and not affiliated with or endorsed by iStoreOS / OpenWrt; trademarks belong to their respective owners. No official support is provided.
- Router APIs are undocumented and may change after a firmware upgrade. Back up your router configuration; use at your own risk.

---

<p align="center"><sub>If this project helps you, please give it a ⭐ Star</sub></p>

<p align="center"><a href="#istoreos-router">⬆ Back to top</a></p>
