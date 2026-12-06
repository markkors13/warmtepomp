"""Keuze van de notify-dienst voor pushmeldingen."""

from __future__ import annotations

from homeassistant.core import HomeAssistant


def meldingsdiensten(hass: HomeAssistant) -> list[str]:
    """notify-diensten die naar een apparaat gaan (geen verzameldiensten)."""
    algemeen = {"notify", "send_message", "persistent_notification"}
    return sorted(
        f"notify.{naam}"
        for naam in hass.services.async_services_for_domain("notify")
        if naam not in algemeen
    )


def standaard_meldingsdienst(hass: HomeAssistant) -> str | None:
    """De telefoon als er precies één Companion-app is (zonder _remote)."""
    telefoons = [
        dienst
        for dienst in meldingsdiensten(hass)
        if dienst.startswith("notify.mobile_app_") and not dienst.endswith("_remote")
    ]
    return telefoons[0] if len(telefoons) == 1 else None
