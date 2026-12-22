"""Voert de legionellaruns en de zonnebuffer uit.

Legionella: rollende planning (legionella.py). Elke keer dat de boiler de
runtemperatuur haalt, begint de teller opnieuw. Het beheer kiest het blok voor
de volgende run opnieuw bij elke nieuwe voorspelling, tot kort voor de start
(VAST_VOOR). Tijdens de run gaat de boiler omhoog, daarna terug.

Zonnebuffer: boiler tijdelijk warmer zolang er zonnestroom over is
(zonnebuffer.py); in het legionellavenster naar runtemperatuur.

De toestand (lopende run of buffer, de temperatuur van daarvoor, de laatste
hete periode en de geplande run) staat in de opslag, zodat een herstart midden
in een run de boiler daarna toch terugzet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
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
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_BENODIGD,
    CONF_AUTO_ZON,
    CONF_BOILER,
    CONF_BOILER_DOEL,
    CONF_BUFFER_OVERSCHOT,
    CONF_BUFFER_TEMPERATUUR,
    CONF_BUITEN,
    CONF_ENERGIE_WARM_WATER,
    CONF_LAADPLANNER,
    CONF_MELDING_DIENST,
    CONF_NETVERMOGEN,
    CONF_NORMALE_TEMPERATUUR,
    CONF_WEER,
    CONF_ZONNEBUFFER,
    MELDING_SOORTEN,
    MELDING_UIT,
    OPSLAG_SLEUTEL,
    OPSLAG_VERSIE,
    SIGNAAL_BIJGEWERKT,
    SOLCAST_ENTITEITEN,
    STANDAARD_NORMALE_TEMPERATUUR,
)
from .legionella import (
    GEHAALD_MARGE,
    Instellingen,
    Periode,
    buffer_doel,
    dagen_sinds,
    is_heet,
    kies_blok,
    venster,
)
from .meldingen import async_toestellen, ontvangers, opgeschoond, startinstellingen
from .prognose import (
    ZonPeriode,
    lees_temperaturen,
    lees_zon,
    temperatuur_op,
    verwacht_overschot_w,
)
from .zonnebuffer import (
    START_NA,
    STANDAARD_OVERSCHOT_W,
    STANDAARD_TEMPERATUUR,
    Besluit,
    Waarneming,
    Zonnebuffer,
    auto_heeft_voorrang,
    haalbaar_doel,
)

_LOGGER = logging.getLogger(__name__)

# Lukt het zetten van de boilertemperatuur niet (ebusd even weg), dan opnieuw.
OPNIEUW = timedelta(minutes=1)
# Zo vaak kijkt de zonnebuffer naar de slimme meter.
ZON_INTERVAL = timedelta(seconds=30)
# Zo vaak kiest de planner het blok opnieuw (nieuwe voorspellingen).
HERPLAN = timedelta(minutes=15)
# Zo lang voor de start ligt het gekozen blok vast.
VAST_VOOR = timedelta(hours=2)
# Zo lang blijft de opgehaalde weersverwachting geldig.
WEER_GELDIG = timedelta(minutes=30)
# Was de boiler langer dan dit niet heet, dan is een nieuwe hete periode begonnen.
NIEUWE_HETE_PERIODE = timedelta(hours=1)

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
        self.instellingen = Instellingen()
        # Laatste moment dat de boiler de runtemperatuur haalde:
        # {"moment", "temperatuur", "bron": "run" | "zonnebuffer" | "boiler"}.
        self.laatste_heet: dict[str, Any] | None = None
        # Gekozen blok voor de volgende run: {"start", "einde", "temperatuur",
        # "stroom_kwh", "zon_kwh", "buiten", "bron", "basis", "vast"}. "basis" is
        # de laatste hete periode waarop de keuze rust.
        self.gepland: dict[str, Any] | None = None
        # Weersverwachting per uur, opgehaald op `_weer_tijd`.
        self._weer: list[tuple[datetime, float]] = []
        self._weer_tijd: datetime | None = None
        # {"run_id", "start", "einde", "temperatuur", "vorige", "hoogste"}
        self.lopend: dict[str, Any] | None = None
        # Laatst afgeronde run, voor het paneel.
        self.laatste: dict[str, Any] | None = None
        # Na "Stoppen": tot dit moment (einde van de dag) geen run.
        self.overslaan_tot: datetime | None = None
        # Pushmeldingen per telefoon: {dienst: {"aan", "soorten"}}.
        self.meldingen: dict[str, dict[str, Any]] = {}
        self._timer: CALLBACK_TYPE | None = None
        # Warmte- en stroomtellers (WarmteTeller); gezet in async_setup_entry.
        self.warmte: Any = None
        self._ontkoppel: list[Callable[[], None]] = []
        # Zonnebuffer: {"start", "temperatuur", "hoogste"} zolang hij loopt.
        self.buffer: dict[str, Any] | None = None
        # Dag van de laatste start (ISO) en de laatst afgeronde buffer.
        self.buffer_dag: str | None = None
        self.buffer_laatste: dict[str, Any] | None = None
        # Waarom de buffer nu niet loopt, voor het paneel.
        self.buffer_reden = ""
        self._zon = Zonnebuffer(self.buffer_temperatuur, self.buffer_overschot)
        self._zon_bezig = False
        # Legionella en zonnebuffer zetten de boiler nooit tegelijk.
        self._slot = asyncio.Lock()

    # -- opslag ---------------------------------------------------------------

    async def async_laad(self) -> None:
        data = await self._store.async_load()
        if data is None:
            self._start_meldingen()
            await self._store.async_save(self._opslag_data())
            return
        self.lopend = data.get("lopend")
        self.laatste = data.get("laatste")
        if "instellingen" in data:
            self.instellingen = Instellingen.van_dict(data["instellingen"])
            self.laatste_heet = data.get("laatste_heet")
            self.gepland = data.get("gepland")
        else:
            # Van het weekschema: temperatuur en duur van de run; een geslaagde
            # vorige run is de laatste hete periode.
            self.instellingen = Instellingen.van_oude_runs(data.get("runs", []))
            if self.laatste and self.laatste.get("gehaald"):
                self.laatste_heet = {
                    "moment": self.laatste["einde"],
                    "temperatuur": self.laatste.get("hoogste"),
                    "bron": "run",
                }
        if (tot := data.get("overslaan_tot")) is not None:
            self.overslaan_tot = dt_util.parse_datetime(tot)
        self.buffer = data.get("buffer")
        self.buffer_dag = data.get("buffer_dag")
        self.buffer_laatste = data.get("buffer_laatste")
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
            "instellingen": self.instellingen.naar_dict(),
            "laatste_heet": self.laatste_heet,
            "gepland": self.gepland,
            "lopend": self.lopend,
            "laatste": self.laatste,
            "overslaan_tot": _iso(self.overslaan_tot),
            "meldingen": self.meldingen,
            "buffer": self.buffer,
            "buffer_dag": self.buffer_dag,
            "buffer_laatste": self.buffer_laatste,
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
        if self.zonnebuffer_aan or self.buffer is not None:
            self._ontkoppel.append(
                async_track_time_interval(self.hass, self._zon_tik, ZON_INTERVAL)
            )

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
        if (state := event.data["new_state"]) is None:
            return
        temp = _getal(state.state)
        if temp is None:
            return
        if self._heet_bijhouden(temp, dt_util.now()):
            # De geplande run vervalt; kies een nieuw blok.
            self.hass.async_create_task(self.async_evalueer())
        for toestand in (self.lopend, self.buffer):
            if toestand is None:
                continue
            if toestand.get("hoogste") is None or temp > toestand["hoogste"]:
                toestand["hoogste"] = temp
                self._store.async_delay_save(self._opslag_data, 60)
                async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)

    # -- instellingen -----------------------------------------------------------

    @property
    def normale_temperatuur(self) -> float:
        return float(
            self.entry.options.get(CONF_NORMALE_TEMPERATUUR, STANDAARD_NORMALE_TEMPERATUUR)
        )

    @property
    def zonnebuffer_aan(self) -> bool:
        """Aan in de opties én de slimme meter is gekoppeld."""
        return bool(self.entry.options.get(CONF_ZONNEBUFFER, True)) and bool(
            self.entry.data.get(CONF_NETVERMOGEN)
        )

    @property
    def buffer_temperatuur(self) -> float:
        return float(self.entry.options.get(CONF_BUFFER_TEMPERATUUR, STANDAARD_TEMPERATUUR))

    @property
    def buffer_overschot(self) -> float:
        return float(self.entry.options.get(CONF_BUFFER_OVERSCHOT, STANDAARD_OVERSCHOT_W))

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

    async def async_bewaar_instellingen(self, instellingen: Instellingen) -> None:
        self.instellingen = instellingen
        self.gepland = None
        await self.async_evalueer()

    async def async_stop_lopend(self) -> bool:
        """Stop de lopende run nu; vandaag geen nieuwe run meer."""
        if self.lopend is None:
            return False
        nu = dt_util.now().astimezone(dt_util.get_default_time_zone())
        self.overslaan_tot = datetime.combine(
            nu.date() + timedelta(days=1), time(0, 0), tzinfo=nu.tzinfo
        )
        self.gepland = None
        await self.async_evalueer()
        return True

    # -- kern ---------------------------------------------------------------------

    def _meting_begin(self) -> dict[str, Any]:
        g = self.gepland or {}
        return {
            "boiler_begin": _getal(self._state(CONF_BOILER)),
            "buiten_begin": _getal(self._state(CONF_BUITEN)),
            "energie_warm_water_begin": _getal(self._state(CONF_ENERGIE_WARM_WATER)),
            "verwacht_stroom_kwh": g.get("stroom_kwh"),
            "verwacht_zon_kwh": g.get("zon_kwh"),
            "verwacht_buiten": g.get("buiten"),
        }

    def _gepland_periode(self) -> Periode | None:
        g = self.gepland
        if g is None or not self.instellingen.actief:
            return None
        start = dt_util.parse_datetime(g["start"])
        einde = dt_util.parse_datetime(g["einde"])
        if start is None or einde is None:
            return None
        return Periode("gepland", start, einde, int(g["temperatuur"]))

    def _periode_nu(self, nu: datetime) -> Periode | None:
        periode = self._gepland_periode()
        if periode is None or not (periode.start <= nu < periode.einde):
            return None
        if self.overslaan_tot is not None and periode.einde <= self.overslaan_tot:
            return None
        return periode

    def _laatste_moment(self) -> datetime | None:
        if self.laatste_heet is None:
            return None
        return dt_util.parse_datetime(self.laatste_heet["moment"])

    def _heet_bijhouden(self, temp: float | None, nu: datetime) -> bool:
        """Houd de laatste hete periode bij. True als daardoor een geplande run
        vervalt (een nieuwe hete periode buiten een run)."""
        if not is_heet(temp, self.instellingen):
            return False
        assert temp is not None
        vorige = self._laatste_moment()
        nieuw = vorige is None or nu - vorige > NIEUWE_HETE_PERIODE
        if nieuw or self.laatste_heet is None:
            bron = "run" if self.lopend else "zonnebuffer" if self.buffer else "boiler"
            hoogste = temp
        else:
            bron = self.laatste_heet.get("bron", "boiler")
            hoogste = max(temp, _getal(self.laatste_heet.get("temperatuur")) or temp)
        self.laatste_heet = {"moment": nu.isoformat(), "temperatuur": hoogste, "bron": bron}
        self._store.async_delay_save(self._opslag_data, 60)
        if not nieuw or self.gepland is None or self.lopend is not None:
            return False
        gepland = self._gepland_periode()
        if gepland is not None and gepland.start > nu and bron == "zonnebuffer":
            dag = gepland.start.astimezone(dt_util.get_default_time_zone())
            self._meld(
                "overbodig",
                "Legionellarun niet nodig",
                f"De zonnebuffer haalde {temp:.0f} °C. De run van {dag:%d-%m %H:%M} vervalt.",
            )
        self.gepland = None
        return True

    async def async_evalueer(self) -> None:
        """Breng de boiler in lijn met de planning en plan het volgende moment."""
        async with self._slot:
            await self._async_evalueer()

    async def _async_evalueer(self) -> None:
        nu = dt_util.now()
        if self.overslaan_tot is not None and nu >= self.overslaan_tot:
            self.overslaan_tot = None
        self._heet_bijhouden(_getal(self._state(CONF_BOILER)), nu)
        await self._async_herplan(nu)
        periode = self._periode_nu(nu)
        gelukt = True
        if periode is not None:
            gelukt = await self._async_start_of_bijwerken(periode)
        elif self.lopend is not None:
            gelukt = await self._async_afronden(nu)
            # De run is voorbij: kies meteen het volgende blok.
            await self._async_herplan(nu)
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
        # Neemt de run het over van de zonnebuffer, dan daarna terug naar de
        # normale temperatuur, niet naar die van de buffer.
        overname = self.lopend is None and self.buffer is not None
        if overname:
            vorige = self.normale_temperatuur
        elif self.lopend is None:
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
        if overname:
            self._buffer_klaar(dt_util.now(), "legionellarun")
        nieuw = self.lopend is None
        self.lopend = {
            "run_id": periode.run_id,
            "start": periode.start.isoformat() if nieuw else self.lopend["start"],
            "einde": periode.einde.isoformat(),
            "temperatuur": periode.temperatuur,
            "vorige": vorige,
            "hoogste": _getal(self._state(CONF_BOILER)) if nieuw else self.lopend.get("hoogste"),
            # Metingen voor het later ijken van het stroommodel van de planner.
            "meting": self._meting_begin() if nieuw else self.lopend.get("meting"),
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
        if meting := self.lopend.get("meting"):
            meting = {
                **meting,
                "boiler_eind": _getal(self._state(CONF_BOILER)),
                "buiten_eind": _getal(self._state(CONF_BUITEN)),
                "energie_warm_water_eind": _getal(self._state(CONF_ENERGIE_WARM_WATER)),
            }
            self.laatste["meting"] = meting
        self.lopend = None
        _LOGGER.info(
            "Legionellarun klaar, hoogste boilertemperatuur %s °C; meting %s", hoogste, meting
        )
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
        if self.instellingen.actief:
            momenten.append(nu + HERPLAN)
        if not momenten:
            return
        moment = min(momenten, key=dt_util.as_utc)

        @callback
        def _afgaan(_: datetime) -> None:
            self._timer = None
            self.hass.async_create_task(self.async_evalueer())

        self._timer = async_track_point_in_utc_time(self.hass, _afgaan, dt_util.as_utc(moment))

    # -- planning -----------------------------------------------------------------

    async def _async_herplan(self, nu: datetime) -> None:
        """Kies het blok voor de volgende run, tenzij het al vastligt."""
        if not self.instellingen.actief:
            self.gepland = None
            return
        if self.lopend is not None:
            return
        basis = self._laatste_moment()
        basis_iso = None if basis is None else basis.isoformat()
        if (g := self.gepland) is not None and g.get("basis") == basis_iso:
            periode = self._gepland_periode()
            if periode is not None and nu < periode.einde and (
                g.get("vast") or periode.start - nu <= VAST_VOOR
            ):
                g["vast"] = True
                return
        temperaturen = await self._async_weer(nu)
        keuze = kies_blok(
            nu,
            basis,
            self.instellingen,
            self.normale_temperatuur,
            self._zon_prognose(),
            lambda moment: temperatuur_op(temperaturen, moment),
            dt_util.get_default_time_zone(),
            niet_voor=self.overslaan_tot,
        )
        self.gepland = {
            "start": keuze.start.isoformat(),
            "einde": keuze.einde.isoformat(),
            "temperatuur": self.instellingen.temperatuur,
            "stroom_kwh": keuze.stroom_kwh,
            "zon_kwh": keuze.zon_kwh,
            "buiten": None if keuze.buiten is None else round(keuze.buiten, 1),
            "bron": keuze.bron,
            "basis": basis_iso,
            "vast": keuze.start - nu <= VAST_VOOR,
        }

    def _zon_prognose(self) -> list[ZonPeriode]:
        """Solcast-perioden (detailedForecast) van vandaag tot dag 7."""
        reeksen = []
        for entity_id in SOLCAST_ENTITEITEN:
            state = self.hass.states.get(entity_id)
            attributen = getattr(state, "attributes", None) or {}
            reeksen.append(attributen.get("detailedForecast"))
        return lees_zon(reeksen)

    async def _async_weer(self, nu: datetime) -> list[tuple[datetime, float]]:
        """Buitentemperatuur per uur uit de weersverwachting (gebufferd)."""
        entity_id = self.entry.data.get(CONF_WEER)
        if not entity_id:
            return []
        if self._weer_tijd is not None and nu - self._weer_tijd < WEER_GELDIG:
            return self._weer
        try:
            antwoord = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity_id, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.debug("Weersverwachting ophalen mislukt: %s", err)
            return self._weer
        verwachting = ((antwoord or {}).get(entity_id) or {}).get("forecast")
        self._weer = lees_temperaturen(verwachting)
        self._weer_tijd = nu
        return self._weer

    def buffer_doel(self, nu: datetime | None = None) -> float:
        """Doeltemperatuur voor een nieuwe zonnebuffer."""
        return buffer_doel(
            nu or dt_util.now(),
            self._laatste_moment(),
            self.instellingen,
            self.buffer_temperatuur,
            dt_util.get_default_time_zone(),
        )

    # -- zonnebuffer --------------------------------------------------------------

    @callback
    def _zon_tik(self, _: datetime | None = None) -> None:
        if self._zon_bezig:
            return
        self._zon_bezig = True

        async def _tik() -> None:
            try:
                await self.async_zon_evalueer()
            finally:
                self._zon_bezig = False

        self.hass.async_create_task(_tik())

    async def async_zon_evalueer(self) -> None:
        """Start of stop de zonnebuffer op grond van meter, auto en boiler."""
        async with self._slot:
            await self._async_zon_evalueer()

    async def _async_zon_evalueer(self) -> None:
        nu = dt_util.now()
        if self.buffer is not None and not self.zonnebuffer_aan:
            if await self._async_zet(self.normale_temperatuur):
                self._buffer_klaar(nu, "uitgezet")
                await self._async_bijgewerkt()
            return
        if not self.zonnebuffer_aan:
            return
        waarneming = Waarneming(
            nu=nu,
            net_w=self._net_w(),
            boiler=_getal(self._state(CONF_BOILER)),
            auto_voorrang=self._auto_voorrang(),
            legionella=self.lopend is not None or self._periode_nu(nu) is not None,
            auto_zon_w=self._auto_zon_w(),
        )
        sinds = None if self.buffer is None else dt_util.parse_datetime(self.buffer["start"])
        dag = None if self.buffer_dag is None else date.fromisoformat(self.buffer_dag)
        doel = self.buffer_doel(nu)
        self._zon.temperatuur = (
            float(self.buffer["temperatuur"]) if self.buffer is not None else doel
        )
        besluit, reden = self._zon.beoordeel(waarneming, sinds, dag)
        if besluit == Besluit.START:
            assert waarneming.boiler is not None and waarneming.overschot_w is not None
            overschot = waarneming.overschot_w
            zon = self._zon_prognose()
            # Blijft het overschot lang genoeg? Anders een lager doel of niet starten.
            gekozen = haalbaar_doel(
                [doel, self.buffer_temperatuur],
                waarneming.boiler,
                lambda duur: verwacht_overschot_w(zon, nu, nu + duur, overschot),
                self.buffer_overschot,
            )
            if gekozen is None:
                if self.buffer_reden != "zon_stopt":
                    self.buffer_reden = "zon_stopt"
                    async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)
                return
            if not await self._async_zet(gekozen):
                return
            self.buffer = {
                "start": nu.isoformat(),
                "temperatuur": gekozen,
                "hoogste": waarneming.boiler,
            }
            self.buffer_dag = nu.date().isoformat()
            self.buffer_reden = ""
            _LOGGER.info(
                "Zonnebuffer gestart: boiler naar %s °C (teruglevering %s W)",
                gekozen,
                waarneming.net_w,
            )
            await self._async_bijgewerkt()
        elif besluit == Besluit.STOP:
            # Bij een legionellarun zet die de boiler zelf; zie _async_start_of_bijwerken.
            if reden == "legionellarun":
                return
            if not await self._async_zet(self.normale_temperatuur):
                return
            self._buffer_klaar(nu, reden)
            await self._async_bijgewerkt()
        elif self.buffer is None and reden != self.buffer_reden:
            self.buffer_reden = reden
            async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)

    def _buffer_klaar(self, nu: datetime, reden: str) -> None:
        assert self.buffer is not None
        self.buffer_laatste = {**self.buffer, "einde": nu.isoformat(), "reden": reden}
        _LOGGER.info(
            "Zonnebuffer klaar (%s), hoogste boilertemperatuur %s °C",
            reden,
            self.buffer.get("hoogste"),
        )
        self.buffer = None
        self.buffer_reden = reden

    async def _async_bijgewerkt(self) -> None:
        await self._async_bewaar()
        async_dispatcher_send(self.hass, SIGNAAL_BIJGEWERKT)

    def _net_w(self) -> float | None:
        """Vermogen op de slimme meter in W; positief = afname."""
        entity_id = self.entry.data.get(CONF_NETVERMOGEN)
        state = self.hass.states.get(entity_id) if entity_id else None
        waarde = _getal(state.state) if state is not None else None
        if waarde is None:
            return None
        attributen = getattr(state, "attributes", {}) or {}
        if attributen.get("unit_of_measurement") == "kW":
            waarde *= 1000
        return waarde

    def _auto_voorrang(self) -> bool:
        entity_id = self.entry.data.get(CONF_LAADPLANNER)
        aangesloten: bool | None = None
        gast = False
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            attributen = getattr(state, "attributes", {}) or {}
            if isinstance(waarde := attributen.get("auto_aangesloten"), bool):
                aangesloten = waarde
            gast = bool(attributen.get("gast"))
        return auto_heeft_voorrang(
            laadplanner_bekend=bool(entity_id),
            aangesloten=aangesloten,
            gast=gast,
            benodigd_kwh=self._benodigd_kwh(),
        )

    def _benodigd_kwh(self) -> float | None:
        """Nog nodig voor het vertrekdoel. Zonder rol of zonder gepland vertrek
        (state unknown) 0; niet beschikbaar of geen getal: None (twijfel)."""
        entity_id = self.entry.data.get(CONF_AUTO_BENODIGD)
        if not entity_id:
            return 0.0
        state = self.hass.states.get(entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            return None
        if state.state == STATE_UNKNOWN:
            return 0.0
        return _getal(state.state)

    def _auto_zon_w(self) -> float | None:
        """Wat de auto nu op zon laadt, in W."""
        entity_id = self.entry.data.get(CONF_AUTO_ZON)
        state = self.hass.states.get(entity_id) if entity_id else None
        waarde = _getal(state.state) if state is not None else None
        if waarde is None:
            return None
        attributen = getattr(state, "attributes", {}) or {}
        if attributen.get("unit_of_measurement") == "kW":
            waarde *= 1000
        return waarde

    # -- hulpjes ----------------------------------------------------------------

    def volgende(self) -> Periode | None:
        """De geplande run, als die nog moet beginnen."""
        periode = self._gepland_periode()
        if periode is None or periode.start <= dt_util.now():
            return None
        return periode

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
        nu = dt_util.now()
        tijdzone = dt_util.get_default_time_zone()
        volgende = self.volgende()
        laatste = self._laatste_moment()
        eerste, uiterlijk = venster(nu, laatste, self.instellingen, tijdzone)
        return {
            "entiteiten": dict(self.entry.data),
            "planning": {
                **self.instellingen.naar_dict(),
                "laatste_heet": self.laatste_heet,
                "dagen_sinds": dagen_sinds(nu, laatste, tijdzone),
                "venster_vanaf": eerste.isoformat(),
                "uiterlijk": uiterlijk.isoformat(),
                "gepland": self.gepland,
                "zonprognose": bool(self._zon_prognose()),
                "weer": bool(self._weer),
            },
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
            "zonnebuffer": {
                "aan": self.zonnebuffer_aan,
                # Doel voor een nieuwe buffer: eigen temperatuur of runtemperatuur.
                "temperatuur": self.buffer_doel(nu),
                "eigen_temperatuur": self.buffer_temperatuur,
                "overschot_w": self.buffer_overschot,
                "wacht_min": round(START_NA.total_seconds() / 60),
                "lopend": self.buffer,
                "laatste": self.buffer_laatste,
                "reden": self.buffer_reden,
                "vandaag": self.buffer_dag == nu.date().isoformat(),
            },
        }
