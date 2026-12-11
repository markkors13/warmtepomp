"""Voert de legionellaruns uit: boiler omhoog bij de start, terug bij het einde.

De toestand (lopende run en de temperatuur van daarvoor) staat in de opslag,
zodat een herstart midden in een run de boiler daarna toch terugzet.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BOILER,
    CONF_BOILER_DOEL,
    CONF_MELDING_DIENST,
    CONF_NORMALE_TEMPERATUUR,
    MELDING_SOORTEN,
    MELDING_UIT,
    OPSLAG_SLEUTEL,
    OPSLAG_VERSIE,
    SIGNAAL_BIJGEWERKT,
    STANDAARD_NORMALE_TEMPERATUUR,
)
from .legionella import LegionellaRun, Periode, lopende_periode, volgende_periode
from .meldingen import async_toestellen, ontvangers, opgeschoond, startinstellingen

_LOGGER = logging.getLogger(__name__)

# Lukt het zetten van de boilertemperatuur niet (ebusd even weg), dan opnieuw.
OPNIEUW = timedelta(minutes=1)
# Marge voor "gehaald": de boilersensor rondt af en schommelt.
GEHAALD_MARGE = 1.0

# Eerste run: overgenomen van de oude planning (zondag 16:00–17:30, 65 °C).
STANDAARD_RUN = {
    "id": "zondag",
    "dagen": [6],
    "start": "16:00",
    "einde": "17:30",
    "temperatuur": 65,
    "actief": True,
}

type WarmtepompConfigEntry = ConfigEntry[LegionellaBeheer]


def _getal(waarde: Any) -> float | None:
    try:
        return float(waarde)
    except (TypeError, ValueError):
        return None


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


class LegionellaBeheer:
    """Houdt de runs bij en schakelt de boilertemperatuur."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, OPSLAG_VERSIE, OPSLAG_SLEUTEL)
        self.runs: list[LegionellaRun] = []
        # {"run_id", "start", "einde", "temperatuur", "vorige", "hoogste"}
        self.lopend: dict[str, Any] | None = None
        # Laatst afgeronde run, voor het paneel.
        self.laatste: dict[str, Any] | None = None
        # Na "Stoppen": tot dit moment geen nieuwe start van dezelfde periode.
        self.overslaan_tot: datetime | None = None
        # Pushmeldingen per telefoon: {dienst: {"aan", "soorten"}}.
        self.meldingen: dict[str, dict[str, Any]] = {}
        self._timer: CALLBACK_TYPE | None = None
        # Warmte- en stroomtellers (WarmteTeller); gezet in async_setup_entry.
        self.warmte: Any = None
        self._ontkoppel: list[Callable[[], None]] = []

    # -- opslag ---------------------------------------------------------------

    async def async_laad(self) -> None:
        data = await self._store.async_load()
        if data is None:
            self.runs = [LegionellaRun.van_dict(STANDAARD_RUN)]  # type: ignore[list-item]
            self._start_meldingen()
            await self._store.async_save(self._opslag_data())
            return
        self.runs = [
            run
            for item in data.get("runs", [])
            if (run := LegionellaRun.van_dict(item)) is not None
        ]
        self.lopend = data.get("lopend")
        self.laatste = data.get("laatste")
        if (tot := data.get("overslaan_tot")) is not None:
            self.overslaan_tot = dt_util.parse_datetime(tot)
        if "meldingen" in data:
            self.meldingen = opgeschoond(data["meldingen"], MELDING_SOORTEN)
        elif self._start_meldingen():
            await self._async_bewaar()

    def _start_meldingen(self) -> bool:
        """Eerste keer: de telefoon uit de oude optie krijgt alle meldingen."""
        oud = self.entry.options.get(CONF_MELDING_DIENST)
        if oud == MELDING_UIT:
            self.meldingen = {}
            return True
        start = startinstellingen(self.hass, oud, MELDING_SOORTEN)
        if start is None:
            return False
        self.meldingen = start
        return True

    def _opslag_data(self) -> dict[str, Any]:
        return {
            "runs": [run.naar_dict() for run in self.runs],
            "lopend": self.lopend,
            "laatste": self.laatste,
            "overslaan_tot": _iso(self.overslaan_tot),
            "meldingen": self.meldingen,
        }

    async def _async_bewaar(self) -> None:
        await self._store.async_save(self._opslag_data())

    # -- levenscyclus ---------------------------------------------------------

    @callback
    def async_start(self) -> None:
        self._ontkoppel.append(
            async_track_state_change_event(
                self.hass, [self.entry.data[CONF_BOILER]], self._boiler_gewijzigd
            )
        )
        self.hass.async_create_task(self.async_evalueer(), eager_start=True)

    @callback
    def async_stop(self) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None
        for ontkoppel in self._ontkoppel:
            ontkoppel()
        self._ontkoppel.clear()

    @callback
    def _boiler_gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        if self.lopend is None or (state := event.data["new_state"]) is None:
            return
        temp = _getal(state.state)
        if temp is None:
            return
        if self.lopend.get("hoogste") is None or temp > self.lopend["hoogste"]:
            self.lopend["hoogste"] = temp
            self._store.async_delay_save(self._opslag_data, 60)
            async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)

    # -- instellingen -----------------------------------------------------------

    @property
    def normale_temperatuur(self) -> float:
        return float(
            self.entry.options.get(CONF_NORMALE_TEMPERATUUR, STANDAARD_NORMALE_TEMPERATUUR)
        )

    async def async_meldingen(self) -> dict[str, Any]:
        """Telefoons en soorten meldingen, voor het paneel."""
        return {
            "toestellen": await async_toestellen(self.hass, self.meldingen, list(MELDING_SOORTEN)),
            "soorten": [
                {"id": soort, "naam": naam, "uitleg": uitleg}
                for soort, (naam, uitleg) in MELDING_SOORTEN.items()
            ],
        }

    async def async_bewaar_melding(self, dienst: str, aan: bool, soorten: list[str]) -> None:
        self.meldingen = {
            **self.meldingen,
            dienst: {"aan": aan, "soorten": [s for s in MELDING_SOORTEN if s in soorten]},
        }
        await self._async_bewaar()

    # -- wijzigingen vanuit het paneel ------------------------------------------

    async def async_bewaar_run(self, run: LegionellaRun) -> None:
        if any(bestaand.id == run.id for bestaand in self.runs):
            self.runs = [run if bestaand.id == run.id else bestaand for bestaand in self.runs]
        else:
            self.runs = [*self.runs, run]
        await self.async_evalueer()

    async def async_verwijder_run(self, run_id: str) -> bool:
        over = [run for run in self.runs if run.id != run_id]
        if len(over) == len(self.runs):
            return False
        self.runs = over
        await self.async_evalueer()
        return True

    async def async_stop_lopend(self) -> bool:
        """Stop de lopende run nu; de periode start daarna niet opnieuw."""
        if self.lopend is None:
            return False
        self.overslaan_tot = dt_util.parse_datetime(self.lopend["einde"])
        await self.async_evalueer()
        return True

    # -- kern ---------------------------------------------------------------------

    def _periode_nu(self, nu: datetime) -> Periode | None:
        periode = lopende_periode(nu, self.runs, dt_util.get_default_time_zone())
        if (
            periode is not None
            and self.overslaan_tot is not None
            and periode.einde <= self.overslaan_tot
        ):
            return None
        return periode

    async def async_evalueer(self) -> None:
        """Breng de boiler in lijn met de planning en plan het volgende moment."""
        nu = dt_util.now()
        if self.overslaan_tot is not None and nu >= self.overslaan_tot:
            self.overslaan_tot = None
        periode = self._periode_nu(nu)
        gelukt = True
        if periode is not None:
            gelukt = await self._async_start_of_bijwerken(periode)
        elif self.lopend is not None:
            gelukt = await self._async_afronden(nu)
        await self._async_bewaar()
        async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)
        self._plan_volgende(nu, periode, opnieuw=not gelukt)

    async def _async_start_of_bijwerken(self, periode: Periode) -> bool:
        if self.lopend is not None and (
            self.lopend["run_id"] == periode.run_id
            and self.lopend["einde"] == periode.einde.isoformat()
            and self.lopend["temperatuur"] == periode.temperatuur
        ):
            return True
        if self.lopend is None:
            huidig = self._boiler_doel()
            # Staat de boiler al op runtemperatuur (bijv. na een storing), dan
            # na afloop terug naar de normale temperatuur, niet naar deze waarde.
            vorige = (
                huidig
                if huidig is not None and huidig < periode.temperatuur
                else self.normale_temperatuur
            )
        else:
            vorige = self.lopend["vorige"]
        if not await self._async_zet(periode.temperatuur):
            return False
        nieuw = self.lopend is None
        self.lopend = {
            "run_id": periode.run_id,
            "start": periode.start.isoformat() if nieuw else self.lopend["start"],
            "einde": periode.einde.isoformat(),
            "temperatuur": periode.temperatuur,
            "vorige": vorige,
            "hoogste": _getal(self._state(CONF_BOILER)) if nieuw else self.lopend.get("hoogste"),
        }
        if nieuw:
            eind = periode.einde.astimezone(dt_util.get_default_time_zone())
            _LOGGER.info("Legionellarun gestart: %s °C tot %s", periode.temperatuur, eind)
            self._meld(
                "gestart",
                "Legionellarun gestart",
                f"De boiler gaat naar {periode.temperatuur} °C tot {eind:%H:%M}.",
            )
        return True

    async def _async_afronden(self, nu: datetime) -> bool:
        assert self.lopend is not None
        vorige = self.lopend["vorige"]
        if not await self._async_zet(vorige):
            return False
        hoogste = self.lopend.get("hoogste")
        temperatuur = self.lopend["temperatuur"]
        gehaald = hoogste is not None and hoogste >= temperatuur - GEHAALD_MARGE
        gestopt = self.overslaan_tot is not None
        self.laatste = {
            "run_id": self.lopend["run_id"],
            "start": self.lopend["start"],
            "einde": nu.isoformat(),
            "temperatuur": temperatuur,
            "hoogste": hoogste,
            "gehaald": gehaald,
            "gestopt": gestopt,
        }
        self.lopend = None
        _LOGGER.info("Legionellarun klaar, hoogste boilertemperatuur %s °C", hoogste)
        bereikt = "onbekend" if hoogste is None else f"{hoogste:.0f} °C"
        soort = "klaar"
        if gestopt:
            titel = "Legionellarun gestopt"
        elif gehaald:
            titel = "Legionellarun klaar"
        else:
            titel = "Legionellarun: doel niet gehaald"
            soort = "mislukt"
        self._meld(
            soort,
            titel,
            f"Hoogste boilertemperatuur {bereikt} (doel {temperatuur} °C). "
            f"De boiler staat weer op {vorige:.0f} °C.",
        )
        return True

    def _plan_volgende(self, nu: datetime, periode: Periode | None, opnieuw: bool) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None
        momenten: list[datetime] = []
        if opnieuw:
            momenten.append(nu + OPNIEUW)
        if periode is not None:
            momenten.append(periode.einde)
        if (volgende := self.volgende()) is not None:
            momenten.append(volgende.start)
        if self.overslaan_tot is not None:
            momenten.append(self.overslaan_tot)
        if not momenten:
            return
        moment = min(momenten, key=dt_util.as_utc)

        @callback
        def _afgaan(_: datetime) -> None:
            self._timer = None
            self.hass.async_create_task(self.async_evalueer())

        self._timer = async_track_point_in_utc_time(self.hass, _afgaan, dt_util.as_utc(moment))

    # -- hulpjes ----------------------------------------------------------------

    def volgende(self) -> Periode | None:
        return volgende_periode(dt_util.now(), self.runs, dt_util.get_default_time_zone())

    def _state(self, rol: str) -> str | None:
        entity_id = self.entry.data.get(rol)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state

    def _boiler_doel(self) -> float | None:
        return _getal(self._state(CONF_BOILER_DOEL))

    async def _async_zet(self, temperatuur: float) -> bool:
        entity_id = self.entry.data[CONF_BOILER_DOEL]
        if self._state(CONF_BOILER_DOEL) is None:
            _LOGGER.warning("%s is niet beschikbaar; over een minuut opnieuw", entity_id)
            return False
        try:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": entity_id, "value": temperatuur},
                blocking=True,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Boilertemperatuur zetten mislukt: %s", err)
            return False
        return True

    def _meld(self, soort: str, titel: str, tekst: str) -> None:
        """Pushmelding naar de telefoons die deze soort willen; anders in HA."""
        diensten = ontvangers(self.hass, self.meldingen, soort)
        if not diensten:
            persistent_notification.async_create(
                self.hass, tekst, title=titel, notification_id="warmtepomp_legionella"
            )
            return

        async def _stuur(dienst: str) -> None:
            domein, _, naam = dienst.partition(".")
            try:
                await self.hass.services.async_call(
                    domein, naam, {"title": titel, "message": tekst}, blocking=True
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Pushmelding via %s mislukt: %s", dienst, err)

        for dienst in diensten:
            self.hass.async_create_task(_stuur(dienst))

    # -- paneel -----------------------------------------------------------------

    def paneel_data(self) -> dict[str, Any]:
        volgende = self.volgende()
        return {
            "entiteiten": dict(self.entry.data),
            "runs": [{**run.naar_dict(), "label": run.label} for run in self.runs],
            "lopend": self.lopend,
            "laatste": self.laatste,
            "volgende": None
            if volgende is None
            else {
                "run_id": volgende.run_id,
                "start": _iso(volgende.start),
                "einde": _iso(volgende.einde),
                "temperatuur": volgende.temperatuur,
            },
            "normale_temperatuur": self.normale_temperatuur,
        }
