"""Websocket-API voor het paneel: legionellaplanning lezen en wijzigen, ruimteregeling lezen."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .beheer import LegionellaBeheer
from .const import DOMAIN, REGELING_NAAM
from .legionella import MAX_TEMPERATUUR, MIN_TEMPERATUUR, Instellingen


def _beheer(hass: HomeAssistant) -> LegionellaBeheer | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def _niet_geladen(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    connection.send_error(msg_id, "niet_geladen", "De Warmtepomp-integratie is niet geladen")


@callback
def async_registreer(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_data)
    websocket_api.async_register_command(hass, ws_regeling)
    websocket_api.async_register_command(hass, ws_planning_bewaren)
    websocket_api.async_register_command(hass, ws_run_stoppen)
    websocket_api.async_register_command(hass, ws_meldingen)
    websocket_api.async_register_command(hass, ws_melding_bewaren)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/data"})
@callback
def ws_data(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (beheer := _beheer(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    connection.send_result(msg["id"], beheer.paneel_data())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/regeling"})
@callback
def ws_regeling(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Configuratie van de ruimteregeling-automatisering, ook voor gebruikers zonder
    beheerdersrechten (automation/config is alleen voor beheerders). Alleen deze ene
    automatisering: de naam staat vast in REGELING_NAAM."""
    entity_id = next(
        (
            s.entity_id
            for s in hass.states.async_all("automation")
            if REGELING_NAAM in (s.name or s.entity_id).lower()
        ),
        None,
    )
    config = None
    if entity_id is not None and (component := hass.data.get("automation")) is not None:
        entiteit = component.get_entity(entity_id)
        config = getattr(entiteit, "raw_config", None)
    connection.send_result(msg["id"], {"entity_id": entity_id, "config": config})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/planning_bewaren",
        vol.Required("actief"): bool,
        vol.Required("interval_dagen"): vol.All(vol.Coerce(int), vol.Range(min=1, max=14)),
        vol.Required("venster_dagen"): vol.All(vol.Coerce(int), vol.Range(min=0, max=13)),
        vol.Required("duur_min"): vol.All(vol.Coerce(int), vol.Range(min=30, max=240)),
        vol.Required("temperatuur"): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_TEMPERATUUR, max=MAX_TEMPERATUUR)
        ),
    }
)
@websocket_api.async_response
async def ws_planning_bewaren(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Instellingen van de legionellaplanning; het blok wordt opnieuw gekozen."""
    if (beheer := _beheer(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    if msg["venster_dagen"] >= msg["interval_dagen"]:
        connection.send_error(msg["id"], "ongeldig", "Het venster moet vóór de laatste dag beginnen")
        return
    instellingen = Instellingen.van_dict({k: msg[k] for k in Instellingen().naar_dict()})
    await beheer.async_bewaar_instellingen(instellingen)
    connection.send_result(msg["id"], beheer.paneel_data())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/run_stoppen"})
@websocket_api.async_response
async def ws_run_stoppen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (beheer := _beheer(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    gestopt = await beheer.async_stop_lopend()
    connection.send_result(msg["id"], {"gestopt": gestopt})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/meldingen"})
@websocket_api.async_response
async def ws_meldingen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Alle telefoons met de Companion-app en welke meldingen ze krijgen."""
    if (beheer := _beheer(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    connection.send_result(msg["id"], await beheer.async_meldingen())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/melding_bewaren",
        vol.Required("dienst"): vol.All(str, vol.Match(r"^notify\.mobile_app_\w+$")),
        vol.Required("aan"): bool,
        vol.Required("soorten"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_melding_bewaren(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (beheer := _beheer(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    await beheer.async_bewaar_melding(msg["dienst"], msg["aan"], msg["soorten"])
    connection.send_result(msg["id"], await beheer.async_meldingen())
