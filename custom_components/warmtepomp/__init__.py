"""Warmtepomp: paneel met status, grafieken en legionellaruns."""

from __future__ import annotations

import hashlib
import inspect
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .beheer import LegionellaBeheer, WarmtepompConfigEntry
from .config_flow import _bestaat
from .const import (
    DOMAIN,
    MELDING_SOORTEN,
    MINOR_VERSIE,
    NIEUWE_ROLLEN,
    PANEEL_COMPONENT,
    PANEEL_STATISCH,
    PANEEL_URL,
    STANDAARD_ENTITEITEN,
    VERVALLEN_ROLLEN,
)
from .meldingen import meld_aan, meld_af
from .warmteteller import WarmteTeller
from .websocket import async_registreer as async_registreer_websocket

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

FRONTEND_MAP = Path(__file__).parent / "frontend"
PANEEL_BESTAND = "warmtepomp-panel.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_registreer_websocket(hass)
    # Een statisch pad kan maar één keer per HA-run geregistreerd worden.
    await hass.http.async_register_static_paths(
        [StaticPathConfig(PANEEL_STATISCH, str(FRONTEND_MAP), cache_headers=False)]
    )
    return True


async def _async_registreer_paneel(hass: HomeAssistant) -> None:
    versie = (await async_get_integration(hass, DOMAIN)).version
    # Hash van het bestand in de URL: na elke wijziging laden browser en
    # Companion-app het nieuwe paneel, ook zonder ander versienummer.
    inhoud = await hass.async_add_executor_job((FRONTEND_MAP / PANEEL_BESTAND).read_bytes)
    versie = f"{versie}-{hashlib.sha256(inhoud).hexdigest()[:10]}"
    extra = {}
    if "handle_safe_area" in inspect.signature(panel_custom.async_register_panel).parameters:
        extra["handle_safe_area"] = True
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEEL_URL,
        webcomponent_name=PANEEL_COMPONENT,
        sidebar_title="Warmtepomp",
        sidebar_icon="mdi:heat-pump-outline",
        module_url=f"{PANEEL_STATISCH}/{PANEEL_BESTAND}?v={versie}",
        require_admin=False,
        **extra,
    )


async def async_migrate_entry(hass: HomeAssistant, entry: WarmtepompConfigEntry) -> bool:
    """Nieuwe rollen krijgen de standaardentiteit; vervallen rollen gaan eruit."""
    if entry.version > 1:
        return False
    data = dict(entry.data)
    for minor in range(entry.minor_version + 1, MINOR_VERSIE + 1):
        for rol in NIEUWE_ROLLEN.get(minor, []):
            standaard = STANDAARD_ENTITEITEN.get(rol)
            if rol not in data and standaard and _bestaat(hass, standaard):
                data[rol] = standaard
        for rol in VERVALLEN_ROLLEN.get(minor, []):
            data.pop(rol, None)
    hass.config_entries.async_update_entry(entry, data=data, minor_version=MINOR_VERSIE)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WarmtepompConfigEntry) -> bool:
    beheer = LegionellaBeheer(hass, entry)
    await beheer.async_laad()
    meld_aan(hass, DOMAIN, "Warmtepomp", MELDING_SOORTEN, beheer.meldingen)
    entry.async_on_unload(lambda: meld_af(hass, DOMAIN))
    beheer.warmte = WarmteTeller(hass, entry)
    await beheer.warmte.async_laad()
    entry.runtime_data = beheer
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    beheer.async_start()
    beheer.warmte.async_start()
    await _async_registreer_paneel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WarmtepompConfigEntry) -> bool:
    entry.runtime_data.async_stop()
    await entry.runtime_data.warmte.async_stop()
    frontend.async_remove_panel(hass, PANEEL_URL, warn_if_unknown=False)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
