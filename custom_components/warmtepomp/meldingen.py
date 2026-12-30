"""Aansluiting op de integratie Configuratie voor pushmeldingen.

Welke telefoon welke melding krijgt, kies je in Configuratie. Deze integratie
meldt daar alleen haar soorten aan. Via `hass.data`, zodat Configuratie niet
geïnstalleerd hoeft te zijn; zonder haar zijn er geen ontvangers en verschijnt
een melding alleen in Home Assistant.

Dit bestand is gelijk in Laadplanner, Warmtepomp en Woning.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback

CONFIGURATIE = "configuratie"
REGISTER = "configuratie_meldingen"
GEGEVENS_VERSIE = 1


@callback
def meld_aan(
    hass: HomeAssistant,
    domein: str,
    naam: str,
    soorten: dict[str, tuple[str, str]],
    start: dict[str, dict[str, Any]],
) -> None:
    """Meld de soorten aan: id -> (naam, uitleg).

    `start` zijn de keuzes per telefoon van vóór Configuratie, als
    {notify-dienst: {"aan", "soorten"}}. Configuratie neemt ze één keer over.
    """
    hass.data.setdefault(REGISTER, {})[domein] = {
        "naam": naam,
        "soorten": {soort: {"naam": n, "uitleg": u} for soort, (n, u) in soorten.items()},
        "start": start,
    }


@callback
def meld_af(hass: HomeAssistant, domein: str) -> None:
    hass.data.get(REGISTER, {}).pop(domein, None)


@callback
def ontvangers(hass: HomeAssistant, domein: str, soort: str) -> list[str]:
    """notify-diensten die deze melding krijgen; leeg zonder Configuratie."""
    gegevens = hass.data.get(CONFIGURATIE)
    if not isinstance(gegevens, dict) or gegevens.get("versie") != GEGEVENS_VERSIE:
        return []
    vraag = gegevens.get("ontvangers")
    return vraag(domein, soort) if callable(vraag) else []
