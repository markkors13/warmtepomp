"""Pushmeldingen: per telefoon aan of uit, en welke soorten meldingen.

De instellingen zijn een dict `{notify-dienst: {"aan": bool, "soorten": [...]}}`.
Een telefoon die er niet in staat (bijv. net gekoppeld) krijgt niets.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import slugify

ALGEMEEN = {"notify", "send_message", "persistent_notification"}
VOORVOEGSEL = "notify.mobile_app_"


def meldingsdiensten(hass: HomeAssistant) -> list[str]:
    """notify-diensten die naar een apparaat gaan (geen verzameldiensten)."""
    return sorted(
        f"notify.{naam}"
        for naam in hass.services.async_services_for_domain("notify")
        if naam not in ALGEMEEN
    )


def _is_telefoon(dienst: str) -> bool:
    return dienst.startswith(VOORVOEGSEL) and not dienst.endswith("_remote")


def _companion_apps(hass: HomeAssistant) -> dict[str, Any]:
    """notify-dienst -> config entry van elke gekoppelde Companion-app.

    Werkt ook bij het opstarten, als de notify-diensten er nog niet zijn.
    """
    apps = {}
    for entry in hass.config_entries.async_entries("mobile_app"):
        if naam := entry.data.get("device_name"):
            apps[f"{VOORVOEGSEL}{slugify(naam)}"] = entry
    return apps


def _telefoons(hass: HomeAssistant) -> set[str]:
    return set(_companion_apps(hass)) | {
        dienst for dienst in meldingsdiensten(hass) if _is_telefoon(dienst)
    }


def startinstellingen(
    hass: HomeAssistant, oude_dienst: str | None, soorten: Iterable[str]
) -> dict[str, dict[str, Any]] | None:
    """Instellingen bij de eerste keer: de oude ene dienst krijgt alles.

    Zonder oude dienst de telefoon als er precies één is. None = (nog) geen
    telefoon gevonden; later opnieuw proberen.
    """
    dienst = oude_dienst
    if not dienst:
        # Zonder "… Remote": dat is geen eigen telefoon.
        telefoons = {d for d in _telefoons(hass) if _is_telefoon(d)}
        dienst = next(iter(telefoons)) if len(telefoons) == 1 else None
    if not dienst:
        return None
    return {dienst: {"aan": True, "soorten": list(soorten)}}


def opgeschoond(ruw: Any, soorten: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Instellingen uit de opslag, zonder onbekende soorten."""
    bekend = set(soorten)
    if not isinstance(ruw, dict):
        return {}
    return {
        str(dienst): {
            "aan": bool(item.get("aan")),
            "soorten": [s for s in item.get("soorten", []) if s in bekend],
        }
        for dienst, item in ruw.items()
        if isinstance(item, dict)
    }


def ontvangers(
    hass: HomeAssistant, instellingen: dict[str, dict[str, Any]], soort: str
) -> list[str]:
    """notify-diensten die deze soort melding krijgen (en nu bestaan)."""
    bestaand = set(meldingsdiensten(hass))
    return [
        dienst
        for dienst, item in instellingen.items()
        if item["aan"] and soort in item["soorten"] and dienst in bestaand
    ]


async def async_toestellen(
    hass: HomeAssistant, instellingen: dict[str, dict[str, Any]], soorten: list[str]
) -> list[dict[str, Any]]:
    """Alle telefoons met hun instellingen, voor het paneel.

    Een nieuwe telefoon staat uit, met alle soorten voorgeselecteerd.
    """
    apps = _companion_apps(hass)
    toestellen = []
    for dienst in _telefoons(hass):
        entry = apps.get(dienst)
        gebruiker = None
        if entry is not None and (user_id := entry.data.get("user_id")):
            if (user := await hass.auth.async_get_user(user_id)) is not None:
                gebruiker = user.name
        if entry is not None:
            naam = entry.title or entry.data.get("device_name")
        else:
            naam = dienst.removeprefix(VOORVOEGSEL).replace("_", " ")
        item = instellingen.get(dienst, {"aan": False, "soorten": list(soorten)})
        toestellen.append(
            {
                "dienst": dienst,
                "naam": naam,
                "gebruiker": gebruiker,
                "aan": item["aan"],
                "soorten": item["soorten"],
            }
        )
    toestellen.sort(key=lambda t: str(t["naam"]).lower())
    return toestellen
