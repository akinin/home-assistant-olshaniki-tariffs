"""Configure which existing Home Assistant tariff helpers will be updated."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import DEFAULT_LIMITS, DOMAIN, PRICE_ENTITIES


def form(values):
    return vol.Schema({
        **{
            vol.Required(key, default=values[key]): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="input_number")
            )
            for key in PRICE_ENTITIES
        },
        **{
            vol.Required(key, default=values[key]): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100_000, step=1, mode=selector.NumberSelectorMode.BOX)
            )
            for key in DEFAULT_LIMITS
        },
    })


def validate(user_input):
    if user_input["first_limit"] >= user_input["second_limit"]:
        return {"second_limit": "invalid_limits"}
    if len({user_input[key] for key in PRICE_ENTITIES}) != len(PRICE_ENTITIES):
        return {"base": "duplicate_helpers"}
    return {}


class TariffConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up one instance for Olshaniki."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        defaults = PRICE_ENTITIES | DEFAULT_LIMITS
        errors = validate(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            return self.async_create_entry(title="Тарифы Ольшаники", data=user_input)
        return self.async_show_form(step_id="user", data_schema=form(defaults | (user_input or {})), errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry):
        return TariffOptionsFlow()


class TariffOptionsFlow(config_entries.OptionsFlowWithReload):
    """Allow the configured helpers and legal consumption thresholds to change."""

    async def async_step_init(self, user_input=None):
        values = self.config_entry.data | self.config_entry.options | (user_input or {})
        errors = validate(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init", data_schema=form(values), errors=errors)
