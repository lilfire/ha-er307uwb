"""Config flow: discover the bridge agent, pair automatically, tune the session."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .bridge_client import AuthFailed, CannotConnect, async_pair
from .const import (
    BODY_PARTS,
    CONF_AUTO_STABLE,
    CONF_BRIDGE_ID,
    CONF_MIN_CHANGE,
    CONF_MIN_LENGTH,
    CONF_PARTS,
    CONF_SESSION_TIMEOUT,
    CONF_STABLE_SECONDS,
    CONF_TOKEN,
    DEFAULT_AUTO_STABLE,
    DEFAULT_MIN_CHANGE,
    DEFAULT_MIN_LENGTH,
    DEFAULT_PARTS,
    DEFAULT_PORT,
    DEFAULT_SESSION_TIMEOUT,
    DEFAULT_STABLE_SECONDS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class ER307ConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_PORT
        self._name: str = "ER307UWB bridge"

    async def _pair(self) -> tuple[dict[str, Any] | None, str | None]:
        """Pair with the bridge. Returns (welcome, error_key)."""
        try:
            welcome = await async_pair(
                async_get_clientsession(self.hass), self._host, self._port, None
            )
        except AuthFailed:
            return None, "already_paired"
        except CannotConnect:
            return None, "cannot_connect"
        if not welcome.get("token"):
            return None, "already_paired"
        return welcome, None

    def _entry_data(self, welcome: dict[str, Any]) -> dict[str, Any]:
        return {
            CONF_HOST: self._host,
            CONF_PORT: self._port,
            CONF_TOKEN: welcome["token"],
            CONF_BRIDGE_ID: welcome["bridge_id"],
            "tapes": {},
        }

    # ------------------------------------------------------------- zeroconf
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        bridge_id = discovery_info.properties.get("id")
        if not bridge_id:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(bridge_id)
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: discovery_info.host, CONF_PORT: discovery_info.port}
        )
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        self._name = f"ER307UWB bridge ({discovery_info.properties.get('host', self._host)})"
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            welcome, error = await self._pair()
            if welcome:
                return self.async_create_entry(title=self._name, data=self._entry_data(welcome))
            errors["base"] = error
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={"name": self._name, "host": self._host},
            errors=errors,
        )

    # ---------------------------------------------------------------- manual
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST]
            self._port = user_input[CONF_PORT]
            welcome, error = await self._pair()
            if welcome:
                await self.async_set_unique_id(welcome["bridge_id"])
                self._abort_if_unique_id_configured()
                self._name = f"ER307UWB bridge ({self._host})"
                return self.async_create_entry(title=self._name, data=self._entry_data(welcome))
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=self._host or ""): str,
                    vol.Required(CONF_PORT, default=self._port): int,
                }
            ),
            errors=errors,
        )

    # ---------------------------------------------------------------- reauth
    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._host = entry_data[CONF_HOST]
        self._port = entry_data[CONF_PORT]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            welcome, error = await self._pair()
            if welcome:
                entry = self._get_reauth_entry()
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_TOKEN: welcome["token"],
                          CONF_BRIDGE_ID: welcome["bridge_id"]},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            description_placeholders={"host": self._host},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return ER307OptionsFlow()


class ER307OptionsFlow(OptionsFlowWithReload):
    """Options; the entry is reloaded when they change."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_PARTS):
                errors[CONF_PARTS] = "no_parts"
            else:
                # Keep the canonical measuring order regardless of click order.
                chosen = set(user_input[CONF_PARTS])
                user_input[CONF_PARTS] = [p for p in BODY_PARTS if p in chosen]
                return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(CONF_PARTS, default=o.get(CONF_PARTS, DEFAULT_PARTS)): SelectSelector(
                    SelectSelectorConfig(
                        options=BODY_PARTS,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                        translation_key="part",
                    )
                ),
                vol.Required(
                    CONF_SESSION_TIMEOUT,
                    default=o.get(CONF_SESSION_TIMEOUT, DEFAULT_SESSION_TIMEOUT),
                ): NumberSelector(
                    NumberSelectorConfig(min=1, max=120, step=1, unit_of_measurement="min",
                                         mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_AUTO_STABLE, default=o.get(CONF_AUTO_STABLE, DEFAULT_AUTO_STABLE)
                ): BooleanSelector(),
                vol.Required(
                    CONF_STABLE_SECONDS,
                    default=o.get(CONF_STABLE_SECONDS, DEFAULT_STABLE_SECONDS),
                ): NumberSelector(
                    NumberSelectorConfig(min=0.5, max=30, step=0.5, unit_of_measurement="s",
                                         mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_MIN_LENGTH, default=o.get(CONF_MIN_LENGTH, DEFAULT_MIN_LENGTH)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=150, step=0.5, unit_of_measurement="cm",
                                         mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_MIN_CHANGE, default=o.get(CONF_MIN_CHANGE, DEFAULT_MIN_CHANGE)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=50, step=0.1, unit_of_measurement="cm",
                                         mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
