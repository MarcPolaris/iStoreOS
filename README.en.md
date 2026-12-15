<div align="center">

# iStoreOS Router

**A first-class Home Assistant integration for iStoreOS / OpenWrt routers**<br>
**iStoreOS 路由器 · Home Assistant 深度集成**

*Local-first · No cloud · No SSH · ubus JSON-RPC only*

[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![Version](https://img.shields.io/github/v/release/MarcPolaris/iStoreOS)](https://github.com/MarcPolaris/iStoreOS/releases)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

English | [简体中文](README.md)
</div>

---

Turn an iStoreOS router into a first-class Home Assistant device: connected clients become device trackers (only the ones actually routed through the box), user-installed services become switches with restart buttons, and system / network / storage health is exposed as sensors — grouped into sub-devices the way iStoreOS itself presents them.

Built for both deployments: **main router** and **side router (旁路由)**. The mode is chosen during setup and can be changed later in the options; entities are rebuilt accordingly.

## Features

- **Sub-device grouping** — one integration, several sub-devices in the UI: System Overview / Interface Monitor / Storage / Services / LAN clients, all attached to a hub device.
- **Main / side router modes** — main mode adds WAN IP, WAN status, Wi-Fi switches and wireless client count; side mode focuses on LAN ports, services, storage and connection tracking. Switching cleans up mode-specific entities automatically.
- **Accurate client tracking** — device trackers are not just the ARP table. By default only devices **actually routed through this router** are tracked (verified via conntrack forwarding records: private source → public destination unicast). Devices that merely use it as DNS are excluded. Broadcast/multicast discovery noise (cameras, printers) is filtered. Optionally track all ARP devices instead.
- **Service control** — pick services from the live list on the router in the options UI (OpenClash, AdGuard Home, Docker, Lucky, SunPanel, DDNSTO, ...); each ticked service gets an on/off switch and a restart button. Plus a "restart device" button.
- **Rich system sensors** — uptime, CPU usage, load 1/5/15m, CPU temperature (shown only when a temperature source exists), memory breakdown, swap, connection tracking count/limit, gateway latency, hostname, kernel, board model, firmware version.
- **Wireless monitoring** — in main-router mode each radio gets a channel sensor (bandwidth and other runtime state in attributes); client trackers carry signal strength and TX/RX rates.
- **VM friendly** — data the box can't provide (no temperature source in a VM, no wireless hardware) simply gets no entity by default, instead of a row of unknowns; optionally show unknowns instead.
- **iStoreOS specifics** — per-mount disk usage across multiple mounts, per-interface RX/TX bytes (shown in GB by default), packets, errors and negotiated link speed.
- **ubus JSON-RPC only** — no SSH, no cloud. Large proc files (conntrack) are pre-filtered on the router with `awk` to bypass rpcd output limits.

## Installation

**Marketplace (recommended)**

[![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MarcPolaris&repository=iStoreOS&category=integration)

Home Assistant 2026.11 replaced HACS with the built-in **Marketplace**. This repository is not in the default catalog, so add it by link:

1. **Settings → Marketplace → Add from link** (top right).
2. Paste `https://github.com/MarcPolaris/iStoreOS`. The content type is detected as **Integration**; pick it manually if the dialog asks.
3. Open the repository and select **Install**.
4. If Home Assistant asks for a restart, restart from the repair, then add the integration under **Settings → Devices & services**.

Already on HACS? Nothing to do - HACS content and custom repositories are migrated automatically when Home Assistant upgrades to 2026.11 or newer.

<details>
<summary>Home Assistant 2026.10 and older (HACS)</summary>

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/MarcPolaris/iStoreOS`, category **Integration**.
2. Search for **iStoreOS** and install it.
3. Restart Home Assistant.

</details>

**Manual**

Copy `custom_components/istoreos_router` into your HA `config/custom_components/` directory and restart. A manual install gets no update notifications.

**Router requirements**

`rpcd` and `uhttpd-mod-ubus` (both ship with iStoreOS by default), root account allowed to log in via ubus.

#### Updating

The Marketplace creates an update entity for this repository. New versions show up under **Settings → Updates** together with their release notes; after updating an integration, restart Home Assistant to apply it.

#### Removing

Open the repository page in the Marketplace, select the three-dot menu → **Uninstall**. If the integration is still configured, remove its entry under **Settings → Devices & services** first, or use **Delete and uninstall**.

## Configuration

When adding the integration: router address, username (default `root`), password, **router mode**.

Options:

| Option | Description |
|---|---|
| Router mode | Main / side router; the integration reloads on change |
| Entity groups | Toggle each of the five groups (System Overview / Interfaces / Storage / Services / Clients) on or off |
| Scan intervals | Separate intervals for system/interface/storage/services and for client tracking, in seconds |
| Hide unavailable data | Off (default) = no entity is created for data the box can't provide; on = entity shows unknown |
| Client name priority | Client display name prefers ipv4 (default) or mac |
| Service control | Tick services to get switches / restart buttons |
| Track all ARP devices | Off (default) = only devices routed through this router; on = everything in the ARP table |
| Offline grace period | Minutes a client stays `home` after its last forwarded traffic |

## Sub-devices & entities

| Sub-device | Entities |
|---|---|
| System Overview (hub) | Uptime, CPU usage, CPU temperature (when available), load, memory breakdown, swap, connection count, gateway latency, hostname/kernel/board/firmware, restart button; main mode adds WAN IP, WAN status, wireless client count, Wi-Fi switches, per-radio channel |
| Interface Monitor | Per-interface IP, link speed, RX/TX bytes, packets, errors, link state |
| Storage | Per-mount usage / total / used / free |
| Services | Switch + restart button per ticked service |
| LAN clients | Online client count, one tracker per routed device (IP/MAC/interface/signal strength and rates) |

## License

[MIT](LICENSE)
