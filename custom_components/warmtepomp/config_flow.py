"""Config flow en options flow voor de Warmtepomp-integratie."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, selector

from .const import (
    CONF_MELDING_DIENST,
    CONF_NORMALE_TEMPERATUUR,
    DOMAIN,
    ENTITEIT_VELDEN,
    MELDING_UIT,
    STANDAARD_ENTITEITEN,
    STANDAARD_NORMALE_TEMPERATUUR,
)
from .meldingen import meldingsdiensten, standaard_meldingsdienst

ROLLEN = {rol for rol, _, _ in ENTITEIT_VELDEN}


def _bestaat(hass: HomeAssistant, entity_id: str) -> bool:
    """Ook kort na een herstart, als de entiteit nog geen state heeft."""
    return (
        hass.states.get(entity_id) is not None
        or er.async_get(hass).async_get(entity_id) is not None
    )


def _entiteit_velden() -> dict[Any, Any]:
    """Zonder defaults: voorgestelde waarden, zodat een veld leeg te maken is."""
    velden: dict[Any, Any] = {}
    for rol, domeinen, verplicht in ENTITEIT_VELDEN:
        sleutel = vol.Required if verplicht else vol.Optional
        velden[sleutel(rol)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=domeinen)
        )
    return velden


def _controleer(hass: HomeAssistant, invoer: dict[str, Any]) -> dict[str, str]:
    return {
        rol: "entiteit_onbekend"
        for rol, waarde in invoer.items()
        if rol in ROLLEN and waarde and not _bestaat(hass, waarde)
    }


class WarmtepompConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = _controleer(self.hass, user_input)
            if not fouten:
                return self.async_create_entry(title="Warmtepomp", data=user_input)
        standaard = {
            rol: entity_id
            for rol, entity_id in STANDAARD_ENTITEITEN.items()
            if _bestaat(self.hass, entity_id)
        }
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_entiteit_velden()), user_input or standaard
            ),
            errors=fouten,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WarmtepompOptionsFlow:
        return WarmtepompOptionsFlow()


class WarmtepompOptionsFlow(OptionsFlowWithReload):
    """Meldingen, normale boilertemperatuur en de gekoppelde entiteiten."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = _controleer(self.hass, user_input)
            if not fouten:
                data = {rol: waarde for rol, waarde in user_input.items() if rol in ROLLEN and waarde}
                opties = {
                    sleutel: waarde for sleutel, waarde in user_input.items() if sleutel not in ROLLEN
                }
                self.hass.config_entries.async_update_entry(self.config_entry, data=data)
                return self.async_create_entry(data=opties)

        diensten = meldingsdiensten(self.hass)
        huidig = self.config_entry.options.get(CONF_MELDING_DIENST) or (
            standaard_meldingsdienst(self.hass) or MELDING_UIT
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_MELDING_DIENST, default=huidig): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[MELDING_UIT, *diensten],
                        translation_key=CONF_MELDING_DIENST,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_NORMALE_TEMPERATUUR,
                    default=self.config_entry.options.get(
                        CONF_NORMALE_TEMPERATUUR, STANDAARD_NORMALE_TEMPERATUUR
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=35, max=60, step=1, unit_of_measurement="°C",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                **_entiteit_velden(),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or dict(self.config_entry.data)
            ),
            errors=fouten,
        )
