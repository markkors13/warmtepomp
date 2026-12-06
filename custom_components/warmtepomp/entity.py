"""Basisklasse: alle entiteiten horen bij één apparaat "Warmtepomp"."""

from __future__ import annotations

from typing import ClassVar

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .beheer import LegionellaBeheer
from .const import DOMAIN, SIGNAAL_BIJGEWERKT


class WarmtepompEntity(Entity):
    """Vaste entity-id `<domein>.warmtepomp_<sleutel>`, naam uit de vertalingen."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _domein: ClassVar[str]

    def __init__(self, beheer: LegionellaBeheer, sleutel: str) -> None:
        self.beheer = beheer
        entry_id = beheer.entry.entry_id
        self.entity_id = f"{self._domein}.{DOMAIN}_{sleutel}"
        self._attr_translation_key = sleutel
        self._attr_unique_id = f"{entry_id}_{sleutel}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Warmtepomp",
            manufacturer="Mark Kors",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAAL_BIJGEWERKT, self._bijgewerkt)
        )

    @callback
    def _bijgewerkt(self) -> None:
        self.async_write_ha_state()
