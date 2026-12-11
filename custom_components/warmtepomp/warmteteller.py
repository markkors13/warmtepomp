"""Telt afgegeven warmte en opgenomen stroom op, voor een eigen COP.

Volgt de invoersensoren en verwerkt elke wijziging; een klok zorgt dat ook
lange stukken zonder wijziging meetellen. De tellers staan in de opslag, zodat
ze na een herstart doorlopen. De sensoren lezen de tellers en de klok schrijft
ze eens per halve minuut weg.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AANVOER,
    CONF_COMPRESSOR,
    CONF_DOORSTROMING,
    CONF_RETOUR,
    CONF_STATUS,
    CONF_VERMOGEN,
    DOMAIN,
    SIGNAAL_WARMTE,
)
from .warmte import Meting, Tellers

KLOK = timedelta(seconds=30)
OPSLAG_SLEUTEL = f"{DOMAIN}_warmte"
OPSLAG_VERSIE = 1
OPSLAAN_NA = 300  # seconden


def _getal(waarde: str | None) -> float | None:
    try:
        return float(waarde)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class WarmteTeller:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, OPSLAG_VERSIE, OPSLAG_SLEUTEL)
        self.tellers = Tellers()
        self._ontkoppel: list[Callable[[], None]] = []

    @property
    def compleet(self) -> bool:
        """Zijn alle rollen gekoppeld die de berekening nodig heeft?"""
        data = self.entry.data
        return all(data.get(rol) for rol in (CONF_VERMOGEN, CONF_DOORSTROMING, CONF_AANVOER, CONF_RETOUR))

    async def async_laad(self) -> None:
        self.tellers = Tellers.van_dict(await self._store.async_load())

    @callback
    def async_start(self) -> None:
        if not self.compleet:
            return
        rollen = (CONF_VERMOGEN, CONF_DOORSTROMING, CONF_AANVOER, CONF_RETOUR, CONF_STATUS, CONF_COMPRESSOR)
        ids = [self.entry.data[rol] for rol in rollen if self.entry.data.get(rol)]
        self._ontkoppel.append(async_track_state_change_event(self.hass, ids, self._gewijzigd))
        self._ontkoppel.append(async_track_time_interval(self.hass, self._klok, KLOK))
        self.tellers.verwerk(self.meting(dt_util.utcnow()))

    async def async_stop(self) -> None:
        for ontkoppel in self._ontkoppel:
            ontkoppel()
        self._ontkoppel.clear()
        if self.compleet:
            self.tellers.verwerk(self.meting(dt_util.utcnow()))
            await self._store.async_save(self.tellers.naar_dict())

    def _waarde(self, rol: str) -> str | None:
        entity_id = self.entry.data.get(rol)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state

    def _vermogen_w(self) -> float | None:
        waarde = _getal(self._waarde(CONF_VERMOGEN))
        if waarde is None:
            return None
        state = self.hass.states.get(self.entry.data[CONF_VERMOGEN])
        eenheid = state.attributes.get("unit_of_measurement") if state else None
        return waarde * 1000 if eenheid == "kW" else waarde

    def meting(self, moment: datetime) -> Meting:
        return Meting(
            moment=moment,
            vermogen_w=self._vermogen_w(),
            doorstroming_lh=_getal(self._waarde(CONF_DOORSTROMING)),
            aanvoer=_getal(self._waarde(CONF_AANVOER)),
            retour=_getal(self._waarde(CONF_RETOUR)),
            status=self._waarde(CONF_STATUS),
            compressor=_getal(self._waarde(CONF_COMPRESSOR)),
        )

    @callback
    def _gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        self.tellers.verwerk(self.meting(dt_util.utcnow()))

    @callback
    def _klok(self, nu: datetime) -> None:
        if self.tellers.verwerk(self.meting(nu)):
            self._store.async_delay_save(self.tellers.naar_dict, OPSLAAN_NA)
        async_dispatcher_send(self.hass, SIGNAAL_WARMTE)
