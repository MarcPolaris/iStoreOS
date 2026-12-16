"""iStoreOS Router 配置流程。

- 首次配置即选运行模式（主路由 / 旁路由）
- 选项页：扫描间隔、运行模式、追踪范围、离线宽限、服务勾选
  （勾哪些服务就出哪些开关/重启按钮）
- 重新认证：路由器改密码后 ubus 登录失败，只需重填账号密码，不必删除重建
- 重新配置：路由器换 IP / 改账号密码，从三竖点菜单改，不必删除重建
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_SCAN_INTERVAL
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    IStoreOSApi,
    IStoreOSAuthError,
    IStoreOSConnectionError,
    IStoreOSError,
)
from .const import (
    ALL_GROUPS,
    CONF_ENABLED_GROUPS,
    CONF_ENABLED_SERVICES,
    CONF_CLIENTS_SCAN_INTERVAL,
    CONF_HIDE_UNAVAILABLE,
    CONF_NAME_PRIORITY,
    CONF_OFFLINE_GRACE,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_ROUTER_MODE,
    CONF_SCAN_INTERVAL as CFG_SCAN_INTERVAL,
    CONF_SYSTEM_SCAN_INTERVAL,
    CONF_TRACK_ALL,
    CONF_UBUS_PATH,
    CONF_USE_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    GROUP_LABELS,
    NAME_PRIORITY_BY_LABEL,
    NAME_PRIORITY_LABELS,
    ROUTER_MODE_BY_LABEL,
    ROUTER_MODES,
    DEFAULT_CLIENTS_SCAN_INTERVAL,
    DEFAULT_HIDE_UNAVAILABLE,
    DEFAULT_NAME_PRIORITY,
    DEFAULT_OFFLINE_GRACE,
    DEFAULT_PORT,
    DEFAULT_ROUTER_MODE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYSTEM_SCAN_INTERVAL,
    DEFAULT_TRACK_ALL,
    DEFAULT_UBUS_PATH,
    DEFAULT_USERNAME,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
    ROUTER_MODE_LABELS,
    SERVICE_WHITELIST,
    SYSTEM_SERVICE_EXCLUDE,
    norm_service,
    service_label,
)


class IStoreOSRouterConfigFlow(ConfigFlow, domain=DOMAIN):
    """添加 iStoreOS 路由器。"""

    VERSION = 1

    def __init__(self) -> None:
        self._reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            username = user_input.get(CONF_USERNAME, DEFAULT_USERNAME).strip()
            password = user_input[CONF_PASSWORD]
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            use_ssl = bool(user_input.get(CONF_USE_SSL, False))
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, True))
            mode_label = user_input.get(CONF_ROUTER_MODE, ROUTER_MODE_LABELS[1])

            session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
            api = IStoreOSApi(
                session, host, username, password, port, use_ssl, verify_ssl
            )
            try:
                result = await api.test_connection()
            except IStoreOSAuthError:
                errors["base"] = "invalid_auth"
            except IStoreOSConnectionError:
                errors["base"] = "cannot_connect"
            except IStoreOSError:
                errors["base"] = "unknown"
            else:
                info = result.get("info", {}) or {}
                hostname = (info.get("hostname", "") or host).strip()
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                data = {
                    CONF_HOST: host,
                    CONF_USERNAME: username,
                    CONF_PASSWORD: password,
                    CONF_PORT: port,
                    CONF_USE_SSL: use_ssl,
                    CONF_VERIFY_SSL: verify_ssl,
                    CONF_UBUS_PATH: DEFAULT_UBUS_PATH,
                }
                options = {
                    CONF_ROUTER_MODE: ROUTER_MODE_BY_LABEL.get(mode_label, DEFAULT_ROUTER_MODE),
                    CFG_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                    CONF_SYSTEM_SCAN_INTERVAL: DEFAULT_SYSTEM_SCAN_INTERVAL,
                    CONF_CLIENTS_SCAN_INTERVAL: DEFAULT_CLIENTS_SCAN_INTERVAL,
                    CONF_ENABLED_GROUPS: list(ALL_GROUPS),
                    CONF_TRACK_ALL: DEFAULT_TRACK_ALL,
                    CONF_OFFLINE_GRACE: DEFAULT_OFFLINE_GRACE,
                    CONF_HIDE_UNAVAILABLE: DEFAULT_HIDE_UNAVAILABLE,
                    CONF_NAME_PRIORITY: DEFAULT_NAME_PRIORITY,
                    CONF_ENABLED_SERVICES: list(SERVICE_WHITELIST),
                }
                return self.async_create_entry(title=hostname, data=data, options=options)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default="192.168.2.2"): str,
                    vol.Required(CONF_USERNAME, default=DEFAULT_USERNAME): str,
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
                    vol.Optional(CONF_USE_SSL, default=False): bool,
                    vol.Optional(CONF_VERIFY_SSL, default=True): bool,
                    vol.Optional(CONF_ROUTER_MODE, default=ROUTER_MODE_LABELS[1]): vol.In(
                        ROUTER_MODE_LABELS
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return IStoreOSOptionsFlow()

    # ---- 重新认证（路由器改了账号/密码）----

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """ubus 登录失败时由协调器/装载流程拉起，直接进确认页。"""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """只重填账号密码：地址/端口/SSL 沿用原配置，登录成功即写回并重载。"""
        entry = self._reauth_entry
        if entry is None:
            return self.async_abort(reason="reauth_failed")

        errors: dict[str, str] = {}
        data = dict(entry.data)
        if user_input is not None:
            username = (user_input.get(CONF_USERNAME) or DEFAULT_USERNAME).strip()
            password = user_input[CONF_PASSWORD]
            new_data = {**data, CONF_USERNAME: username, CONF_PASSWORD: password}
            verify_ssl = bool(new_data.get(CONF_VERIFY_SSL, True))
            session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
            api = IStoreOSApi(
                session,
                new_data[CONF_HOST],
                username,
                password,
                int(new_data.get(CONF_PORT, DEFAULT_PORT)),
                bool(new_data.get(CONF_USE_SSL, False)),
                verify_ssl,
                new_data.get(CONF_UBUS_PATH, DEFAULT_UBUS_PATH),
            )
            try:
                await api.test_connection()
            except IStoreOSAuthError:
                errors["base"] = "invalid_auth"
            except IStoreOSConnectionError:
                errors["base"] = "cannot_connect"
            except IStoreOSError:
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry, data=new_data, reason="reauth_successful"
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=data.get(CONF_USERNAME, DEFAULT_USERNAME)
                    ): str,
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "host": str(data.get(CONF_HOST, "")),
                "port": str(data.get(CONF_PORT, DEFAULT_PORT)),
            },
        )

    # ---- 重新配置（路由器换 IP / 改账号密码，无需删了重建）----

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """三竖点菜单的「重新配置」：可改 IP/端口/账号/密码/SSL。"""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        data = dict(entry.data)
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            username = user_input.get(CONF_USERNAME, DEFAULT_USERNAME).strip()
            password = user_input[CONF_PASSWORD]
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            use_ssl = bool(user_input.get(CONF_USE_SSL, False))
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, True))

            session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
            api = IStoreOSApi(
                session, host, username, password, port, use_ssl, verify_ssl,
                data.get(CONF_UBUS_PATH, DEFAULT_UBUS_PATH),
            )
            try:
                result = await api.test_connection()
            except IStoreOSAuthError:
                errors["base"] = "invalid_auth"
            except IStoreOSConnectionError:
                errors["base"] = "cannot_connect"
            except IStoreOSError:
                errors["base"] = "unknown"
            else:
                info = result.get("info", {}) or {}
                hostname = (info.get("hostname", "") or host).strip()
                new_data = {
                    **data,
                    CONF_HOST: host,
                    CONF_USERNAME: username,
                    CONF_PASSWORD: password,
                    CONF_PORT: port,
                    CONF_USE_SSL: use_ssl,
                    CONF_VERIFY_SSL: verify_ssl,
                }
                # unique_id 原本是旧 IP，换 IP 后必须同步，否则旧 ID 残留
                await self.async_set_unique_id(host)
                return self.async_update_reload_and_abort(
                    entry,
                    data=new_data,
                    unique_id=host,
                    title=hostname,
                    reason="reconfigure_successful",
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=data.get(CONF_HOST, "")): str,
                    vol.Required(
                        CONF_USERNAME, default=data.get(CONF_USERNAME, DEFAULT_USERNAME)
                    ): str,
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                    vol.Optional(
                        CONF_PORT, default=data.get(CONF_PORT, DEFAULT_PORT)
                    ): int,
                    vol.Optional(
                        CONF_USE_SSL, default=data.get(CONF_USE_SSL, False)
                    ): bool,
                    vol.Optional(
                        CONF_VERIFY_SSL, default=data.get(CONF_VERIFY_SSL, True)
                    ): bool,
                }
            ),
            errors=errors,
        )


class IStoreOSOptionsFlow(OptionsFlow):
    """集成选项（config_entry 由 HA 框架自动注入，不能手动赋值）。

    注意：HA 2025.3+ 的 OptionsFlow.config_entry 是只读属性，旧写法
    ``__init__`` 里手动赋值会抛异常 -> 配置向导报 500。
    """

    async def _fetch_services(self) -> dict[str, str]:
        """登录路由器拿实时服务列表（rc list），失败则退回默认白名单。"""
        data = self.config_entry.data
        try:
            session = async_get_clientsession(
                self.hass, verify_ssl=bool(data.get(CONF_VERIFY_SSL, True))
            )
            api = IStoreOSApi(
                session,
                data[CONF_HOST],
                data.get(CONF_USERNAME, DEFAULT_USERNAME),
                data[CONF_PASSWORD],
                int(data.get(CONF_PORT, DEFAULT_PORT)),
                bool(data.get(CONF_USE_SSL, False)),
                bool(data.get(CONF_VERIFY_SSL, True)),
                data.get(CONF_UBUS_PATH, DEFAULT_UBUS_PATH),
            )
            await api.login()
            services = await api.get_services()
            if services:
                return {
                    name: service_label(name)
                    for name in sorted(services)
                    if name not in SYSTEM_SERVICE_EXCLUDE
                }
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("选项页拉取服务列表失败，使用默认白名单: %s", err)
        return {name: service_label(name) for name in sorted(SERVICE_WHITELIST)}

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            options = dict(self.config_entry.options)
            options[CONF_SYSTEM_SCAN_INTERVAL] = int(
                user_input.get(CONF_SYSTEM_SCAN_INTERVAL, DEFAULT_SYSTEM_SCAN_INTERVAL)
            )
            options[CONF_CLIENTS_SCAN_INTERVAL] = int(
                user_input.get(CONF_CLIENTS_SCAN_INTERVAL, DEFAULT_CLIENTS_SCAN_INTERVAL)
            )
            new_mode_label = user_input.get(CONF_ROUTER_MODE)
            if new_mode_label:
                options[CONF_ROUTER_MODE] = ROUTER_MODE_BY_LABEL.get(
                    new_mode_label, DEFAULT_ROUTER_MODE
                )
            options[CONF_ENABLED_GROUPS] = list(
                user_input.get(CONF_ENABLED_GROUPS) or []
            )
            options[CONF_ENABLED_SERVICES] = list(
                user_input.get(CONF_ENABLED_SERVICES) or []
            )
            options[CONF_TRACK_ALL] = bool(
                user_input.get(CONF_TRACK_ALL, DEFAULT_TRACK_ALL)
            )
            options[CONF_OFFLINE_GRACE] = int(
                user_input.get(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE)
            )
            options[CONF_HIDE_UNAVAILABLE] = bool(
                user_input.get(CONF_HIDE_UNAVAILABLE, DEFAULT_HIDE_UNAVAILABLE)
            )
            prio_label = user_input.get(CONF_NAME_PRIORITY)
            if prio_label:
                options[CONF_NAME_PRIORITY] = NAME_PRIORITY_BY_LABEL.get(
                    prio_label, DEFAULT_NAME_PRIORITY
                )
            return self.async_create_entry(title="", data=options)

        opts = self.config_entry.options
        cur_mode = opts.get(CONF_ROUTER_MODE, DEFAULT_ROUTER_MODE)
        cur_label = ROUTER_MODES.get(cur_mode, ROUTER_MODES[DEFAULT_ROUTER_MODE])
        # 分组开关：旧配置没有该字段时视为全选
        cur_groups = opts.get(CONF_ENABLED_GROUPS)
        if cur_groups is None:
            cur_groups = list(ALL_GROUPS)
        cur_priority = opts.get(CONF_NAME_PRIORITY, DEFAULT_NAME_PRIORITY)
        cur_priority_label = {
            v: k for k, v in NAME_PRIORITY_BY_LABEL.items()
        }.get(cur_priority, DEFAULT_NAME_PRIORITY)
        cur_enabled = opts.get(CONF_ENABLED_SERVICES)
        if cur_enabled is None:
            cur_enabled = list(SERVICE_WHITELIST)

        service_options = await self._fetch_services()
        # cv.multi_select 的 value 必须都在 options 里；按归一化名匹配，
        # 让旧白名单写法（iptv_sniffer）对上真实服务名（iptv-sniffer）
        by_norm = {norm_service(k): k for k in service_options}
        cur_enabled = [
            by_norm[norm_service(s)] for s in cur_enabled if norm_service(s) in by_norm
        ]

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    # 核心特性保持最前：主路由 / 旁路由
                    vol.Optional(CONF_ROUTER_MODE, default=cur_label): vol.In(
                        ROUTER_MODE_LABELS
                    ),
                    vol.Optional(CONF_ENABLED_GROUPS, default=cur_groups): cv.multi_select(
                        GROUP_LABELS
                    ),
                    vol.Optional(
                        CONF_SYSTEM_SCAN_INTERVAL,
                        default=opts.get(
                            CONF_SYSTEM_SCAN_INTERVAL, opts.get(CONF_SCAN_INTERVAL)
                            or DEFAULT_SYSTEM_SCAN_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)),
                    vol.Optional(
                        CONF_CLIENTS_SCAN_INTERVAL,
                        default=opts.get(
                            CONF_CLIENTS_SCAN_INTERVAL, opts.get(CONF_SCAN_INTERVAL)
                            or DEFAULT_CLIENTS_SCAN_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)),
                    vol.Optional(CONF_ENABLED_SERVICES, default=cur_enabled): cv.multi_select(
                        service_options
                    ),
                    vol.Optional(
                        CONF_TRACK_ALL,
                        default=opts.get(CONF_TRACK_ALL, DEFAULT_TRACK_ALL),
                    ): bool,
                    vol.Optional(
                        CONF_OFFLINE_GRACE,
                        default=opts.get(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE),
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
                    vol.Optional(
                        CONF_HIDE_UNAVAILABLE,
                        default=opts.get(CONF_HIDE_UNAVAILABLE, DEFAULT_HIDE_UNAVAILABLE),
                    ): bool,
                    vol.Optional(CONF_NAME_PRIORITY, default=cur_priority_label): vol.In(
                        NAME_PRIORITY_LABELS
                    ),
                }
            ),
            errors=errors,
        )
