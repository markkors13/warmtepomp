"""Binaire sensor: loopt er nu een legionellarun?"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .beheer import WarmtepompConfigEntry
from .entity import WarmtepompEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WarmtepompConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LegionellaActief(entry.runtime_data, "legionellarun")])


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
