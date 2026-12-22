"""Binaire sensoren: loopt er nu een legionellarun of een zonnebuffer?"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .beheer import WarmtepompConfigEntry
from .entity import WarmtepompEntity
from .zonnebuffer import START_NA


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WarmtepompConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            LegionellaActief(entry.runtime_data, "legionellarun"),
            ZonnebufferActief(entry.runtime_data, "zonnebuffer"),
        ]
    )


class LegionellaActief(WarmtepompEntity, BinarySensorEntity):
    _domein = "binary_sensor"
    _attr_icon = "mdi:bacteria-outline"

    @property
    def is_on(self) -> bool:
        return self.beheer.lopend is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        lopend = self.beheer.lopend
        if lopend is None:
            return {}
        return {
            "einde": lopend["einde"],
            "temperatuur": lopend["temperatuur"],
            "hoogste": lopend.get("hoogste"),
        }


class ZonnebufferActief(WarmtepompEntity, BinarySensorEntity):
    _domein = "binary_sensor"
    _attr_icon = "mdi:solar-power-variant"

    @property
    def is_on(self) -> bool:
        return self.beheer.buffer is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        buffer = self.beheer.buffer
        if buffer is None:
            return {
                "aan": self.beheer.zonnebuffer_aan,
                "reden": self.beheer.buffer_reden,
                # Doel voor een nieuwe buffer (in het legionellavenster de runtemperatuur).
                "doel": self.beheer.buffer_doel(),
                # Zo lang moet er overschot zijn voor de buffer start (voor de panelen).
                "wacht_min": round(START_NA.total_seconds() / 60),
            }
        return {
            "aan": self.beheer.zonnebuffer_aan,
            "start": buffer["start"],
            "temperatuur": buffer["temperatuur"],
            "hoogste": buffer.get("hoogste"),
        }
