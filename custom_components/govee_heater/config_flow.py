"""Config flow for the Govee Space Heater integration."""

from collections.abc import Mapping
import hashlib
import logging
from typing import Any, override

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import probatio

from .api import GoveeAuthError, GoveeClient, GoveeConnectionError, GoveeError
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import GoveeHeaterConfigEntry, min_scan_interval
from .models import Heater

_LOGGER = logging.getLogger(__name__)

TITLE = "Govee Heaters"
DEVELOPER_URL = "https://developer.govee.com/reference/apply-you-govee-api-key"

STEP_USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(probatio.Secret(CONF_API_KEY)): selector.TextSelector(
            selector.TextSelectorConfig(
                type=selector.TextSelectorType.PASSWORD, autocomplete="off"
            )
        )
    }
)


def key_id(api_key: str) -> str:
    """Return a stable ID for an API key without storing the key twice.

    Govee exposes no account ID, so the key itself identifies the account.
    """
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


class GoveeHeaterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Govee API key."""

    VERSION = 1

    async def _async_validate(
        self, api_key: str
    ) -> tuple[dict[str, str], list[Heater]]:
        """Check the key and return (errors, heaters on the account)."""
        client = GoveeClient(async_get_clientsession(self.hass), api_key)
        try:
            devices = await client.async_get_devices()
        except GoveeAuthError:
            return {"base": "invalid_auth"}, []
        except GoveeConnectionError:
            return {"base": "cannot_connect"}, []
        except GoveeError:
            _LOGGER.exception("Unexpected response from the Govee API")
            return {"base": "unknown"}, []
        return {}, [h for raw in devices if (h := Heater.from_api(raw)) is not None]

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the API key; every heater on the account is added."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            await self.async_set_unique_id(key_id(api_key))
            self._abort_if_unique_id_configured()
            errors, heaters = await self._async_validate(api_key)
            if not errors and not heaters:
                errors = {"base": "no_heaters"}
            if not errors:
                return self.async_create_entry(
                    title=TITLE, data={CONF_API_KEY: api_key}
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
            description_placeholders={"developer_url": DEVELOPER_URL},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start again after Govee rejected the stored key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        return await self._async_step_new_key(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the key of an existing entry."""
        return await self._async_step_new_key(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _async_step_new_key(
        self,
        step_id: str,
        entry: GoveeHeaterConfigEntry,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Swap in a new key; a new key means a new unique ID."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            unique_id = key_id(api_key)
            if any(
                other.unique_id == unique_id and other.entry_id != entry.entry_id
                for other in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            errors, heaters = await self._async_validate(api_key)
            known = {
                ident
                for device in dr.async_entries_for_config_entry(
                    dr.async_get(self.hass), entry.entry_id
                )
                for domain, ident in device.identifiers
                if domain == DOMAIN
            }
            # The key is all that identifies an account, so tell accounts apart
            # by their heaters: a different account would remove ours.
            if (
                not errors
                and known
                and heaters
                and not known & {heater.device_id for heater in heaters}
            ):
                return self.async_abort(reason="wrong_account")
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, unique_id=unique_id, data={CONF_API_KEY: api_key}
                )

        return self.async_show_form(
            step_id=step_id,
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
            description_placeholders={"developer_url": DEVELOPER_URL},
        )

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: GoveeHeaterConfigEntry,
    ) -> GoveeHeaterOptionsFlow:
        """Return the options flow."""
        return GoveeHeaterOptionsFlow()


class GoveeHeaterOptionsFlow(OptionsFlowWithReload):
    """Let the user choose how often heaters are polled."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        heater_count = len(self.config_entry.runtime_data.data.heaters)
        shortest = max(MIN_SCAN_INTERVAL, min_scan_interval(heater_count))
        if user_input is not None:
            interval = int(user_input[CONF_SCAN_INTERVAL])
            if interval < shortest:
                errors[CONF_SCAN_INTERVAL] = "too_frequent"
            else:
                return self.async_create_entry(data={CONF_SCAN_INTERVAL: interval})

        schema = probatio.Schema(
            {
                probatio.Required(CONF_SCAN_INTERVAL): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                user_input
                or {
                    CONF_SCAN_INTERVAL: self.config_entry.options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                    )
                },
            ),
            errors=errors,
            description_placeholders={
                "heaters": str(heater_count),
                "shortest": str(shortest),
            },
        )
