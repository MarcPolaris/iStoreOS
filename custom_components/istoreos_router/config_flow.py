"""iStoreOS Router 配置流程。"""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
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
    CONF_OFFLINE_GRACE,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_ROUTER_MODE,
    CONF_SCAN_INTERVAL as CFG_SCAN_INTERVAL,
    CONF_TRACK_ALL,
    CONF_UBUS_PATH,
    CONF_USE_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    ROUTER_MODE_BY_LABEL,
    ROUTER_MODES,
    DEFAULT_OFFLINE_GRACE,
    DEFAULT_PORT,
    DEFAULT_ROUTER_MODE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TRACK_ALL,
    DEFAULT_UBUS_PATH,
    DEFAULT_USERNAME,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
    ROUTER_MODE_LABELS,
)


class IStoreOSRouterConfigFlow(ConfigFlow, domain=DOMAIN):
    """添加 iStoreOS 路由器。"""

    VERSION = 1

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
                    CONF_TRACK_ALL: DEFAULT_TRACK_ALL,
                    CONF_OFFLINE_GRACE: DEFAULT_OFFLINE_GRACE,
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
        return IStoreOSOptionsFlow(config_entry)


class IStoreOSOptionsFlow(OptionsFlow):
    """集成选项：扫描间隔、运行模式。"""

    def __init__(self, config_entry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            new_mode_label = user_input.get(CONF_ROUTER_MODE)
            options = dict(self.config_entry.options)
            options[CFG_SCAN_INTERVAL] = int(
                user_input.get(CFG_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )
            if new_mode_label:
                options[CONF_ROUTER_MODE] = ROUTER_MODE_BY_LABEL.get(
                    new_mode_label, DEFAULT_ROUTER_MODE
                )
            options[CONF_TRACK_ALL] = bool(user_input.get(CONF_TRACK_ALL, DEFAULT_TRACK_ALL))
            options[CONF_OFFLINE_GRACE] = int(
                user_input.get(CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE)
            )
            return self.async_create_entry(title="", data=options)

        cur_mode = self.config_entry.options.get(CONF_ROUTER_MODE, DEFAULT_ROUTER_MODE)
        cur_label = ROUTER_MODES.get(cur_mode, ROUTER_MODES[DEFAULT_ROUTER_MODE])
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CFG_SCAN_INTERVAL,
                        default=self.config_entry.options.get(
                            CFG_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)),
                    vol.Optional(CONF_ROUTER_MODE, default=cur_label): vol.In(
                        ROUTER_MODE_LABELS
                    ),
                    vol.Optional(
                        CONF_TRACK_ALL,
                        default=self.config_entry.options.get(CONF_TRACK_ALL, DEFAULT_TRACK_ALL),
                    ): bool,
                    vol.Optional(
                        CONF_OFFLINE_GRACE,
                        default=self.config_entry.options.get(
                            CONF_OFFLINE_GRACE, DEFAULT_OFFLINE_GRACE
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
                }
            ),
            errors=errors,
        )
