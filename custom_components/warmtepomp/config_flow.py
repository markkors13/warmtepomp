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
    CONF_BUFFER_OVERSCHOT,
    CONF_BUFFER_TEMPERATUUR,
    CONF_NORMALE_TEMPERATUUR,
    CONF_ZONNEBUFFER,
    DOMAIN,
    ENTITEIT_VELDEN,
    MINOR_VERSIE,
    STANDAARD_ENTITEITEN,
    STANDAARD_NORMALE_TEMPERATUUR,
)
from .zonnebuffer import STANDAARD_OVERSCHOT_W, STANDAARD_TEMPERATUUR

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
    MINOR_VERSION = MINOR_VERSIE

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
    """Normale boilertemperatuur, zonnebuffer en de gekoppelde entiteiten."""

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

        # Pushmeldingen stel je per telefoon in op het tabblad Instellingen.
        opties = self.config_entry.options
        schema = vol.Schema(
            {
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
                vol.Required(
                    CONF_ZONNEBUFFER, default=opties.get(CONF_ZONNEBUFFER, True)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_BUFFER_TEMPERATUUR,
                    default=opties.get(CONF_BUFFER_TEMPERATUUR, STANDAARD_TEMPERATUUR),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=52, max=65, step=1, unit_of_measurement="°C",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_BUFFER_OVERSCHOT,
                    default=opties.get(CONF_BUFFER_OVERSCHOT, STANDAARD_OVERSCHOT_W),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=500, max=10000, step=100, unit_of_measurement="W",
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
