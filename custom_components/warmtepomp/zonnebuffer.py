"""Zonnebuffer: boiler extra opwarmen op zonnestroom die over is.

Pure logica zonder Home Assistant, zodat ze los te testen is. Het beheer geeft
elke halve minuut een waarneming; deze module zegt of de buffer moet starten
of stoppen.

Verdeling met de auto (Laadplanner):
- Heeft de auto nog energie nodig voor zijn vertrekdoel, dan gaat hij voor.
- Is het vertrekdoel gehaald, dan laadt de auto alleen nog op zon tot zijn
  laadlimiet. Dat laden telt mee als overschot: is het samen met de
  teruglevering genoeg voor de boiler, dan gaat de boiler voor en laadt de
  auto met wat overblijft (de Peblar regelt in zonmodus op de meter). Is het
  te weinig voor de boiler, dan gaat het naar de auto.

Doeltemperatuur: zijn eigen temperatuur, of in het legionellavenster de
runtemperatuur (zie legionella.buffer_doel). Voor de start kijkt het beheer met
de zonvoorspelling vooruit (`haalbaar_doel`): blijft het overschot niet lang
genoeg voor dat doel, dan een lager doel, of geen start ("zon_stopt").
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

STANDAARD_TEMPERATUUR = 60
STANDAARD_OVERSCHOT_W = 2500
# Zo lang moet het overschot er onafgebroken zijn voor een start.
START_NA = timedelta(minutes=10)
# Zo lang moet de woning onafgebroken meer dan STOP_AFNAME_W afnemen voor een stop.
STOP_NA = timedelta(minutes=15)
STOP_AFNAME_W = 1000
# Een buffer duurt nooit langer dan dit (vangnet).
MAX_DUUR = timedelta(hours=3)
# De thermostaat laadt de boiler pas als die zoveel onder het doel zit
# (cylinderchargehystmode, gecontroleerd op 2026-12-13).
HYSTERESE = 8
# Marge voor "op temperatuur": de boilersensor rondt af en schommelt.
MARGE = 1.0
# Onder dit vermogen (W) laadt de auto niet op zon: meetruis.
AUTO_LAADT_W = 50
# De auto heeft zijn vertrekdoel als er minder dan dit (kWh) nodig is.
AUTO_DOEL_MARGE_KWH = 0.05
# Opwarmtijd van de boiler: ~5 minuten per graad (50 → 60 °C in ~50 minuten).
MINUTEN_PER_GRAAD = 5
MIN_OPWARMTIJD = timedelta(minutes=15)


def opwarmtijd(boiler: float, doel: float) -> timedelta:
    """Hoe lang de warmtepomp naar verwachting nodig heeft voor dit doel."""
    return max(timedelta(minutes=MINUTEN_PER_GRAAD * max(doel - boiler, 0.0)), MIN_OPWARMTIJD)


def haalbaar_doel(
    doelen: Iterable[float],
    boiler: float,
    verwacht_w: Callable[[timedelta], float | None],
    drempel_w: float,
) -> float | None:
    """Het hoogste doel waarvoor het overschot naar verwachting lang genoeg
    blijft. `verwacht_w(duur)` geeft het gemiddelde verwachte overschot over de
    komende `duur`, of None zonder voorspelling (dan geldt het doel als
    haalbaar). Een doel waarvoor de boiler al te warm is om te laden, telt niet.
    """
    for doel in sorted(set(doelen), reverse=True):
        if boiler > doel - HYSTERESE:
            continue
        gemiddeld = verwacht_w(opwarmtijd(boiler, doel))
        if gemiddeld is None or gemiddeld >= drempel_w:
            return doel
    return None


class Besluit(StrEnum):
    GEEN = "geen"
    START = "start"
    STOP = "stop"


@dataclass(frozen=True)
class Waarneming:
    nu: datetime
    # Vermogen op de slimme meter: positief = afname, negatief = teruglevering.
    net_w: float | None
    boiler: float | None
    auto_voorrang: bool
    legionella: bool
    # Wat de auto nu op zon laadt (W). Telt mee als overschot zolang de auto
    # geen voorrang heeft.
    auto_zon_w: float | None = None

    @property
    def overschot_w(self) -> float | None:
        """Zonnestroom die naar de boiler kan: teruglevering plus zonladen."""
        if self.net_w is None:
            return None
        auto = 0.0 if self.auto_voorrang else max(self.auto_zon_w or 0.0, 0.0)
        return -self.net_w + auto


def auto_heeft_voorrang(
    laadplanner_bekend: bool,
    aangesloten: bool | None,
    gast: bool,
    benodigd_kwh: float | None,
) -> bool:
    """Gaat de auto voor? Alleen als hij nog energie nodig heeft voor zijn
    vertrekdoel. Bij twijfel wel.

    laadplanner_bekend: de rol is ingevuld. Zonder Laadplanner geen voorrang.
    aangesloten: None als de Laadplanner niet beschikbaar is.
    benodigd_kwh: nog nodig voor het vertrekdoel; 0 zonder vertrek, None als
    het onbekend is.
    """
    if not laadplanner_bekend:
        return False
    if aangesloten is None:
        return True
    if not aangesloten:
        return False
    if gast or benodigd_kwh is None:
        return True
    return benodigd_kwh > AUTO_DOEL_MARGE_KWH


class Zonnebuffer:
    """Houdt bij hoe lang er overschot of afname is en besluit."""

    def __init__(self, temperatuur: float, overschot_w: float) -> None:
        self.temperatuur = temperatuur
        self.overschot_w = overschot_w
        self.overschot_sinds: datetime | None = None
        self.afname_sinds: datetime | None = None
        # Laatst gemeten overschot voor de boiler (W), voor het paneel.
        self.overschot_nu: float | None = None

    @property
    def start_grens(self) -> float:
        """Hoogste boilertemperatuur waarbij de warmtepomp nog gaat laden."""
        return self.temperatuur - HYSTERESE

    def _bijhouden(self, w: Waarneming) -> None:
        self.overschot_nu = w.overschot_w
        if w.overschot_w is not None and w.overschot_w >= self.overschot_w:
            self.overschot_sinds = self.overschot_sinds or w.nu
        else:
            self.overschot_sinds = None
        if w.net_w is not None and w.net_w > STOP_AFNAME_W:
            self.afname_sinds = self.afname_sinds or w.nu
        else:
            self.afname_sinds = None

    def beoordeel(
        self,
        w: Waarneming,
        lopend_sinds: datetime | None,
        laatste_dag: date | None,
    ) -> tuple[Besluit, str]:
        """lopend_sinds: start van de lopende buffer (None = geen buffer).
        laatste_dag: dag van de laatste start (hooguit één buffer per dag)."""
        self._bijhouden(w)
        if lopend_sinds is not None:
            if w.legionella:
                return Besluit.STOP, "legionellarun"
            if w.auto_voorrang:
                return Besluit.STOP, "auto"
            if w.boiler is not None and w.boiler >= self.temperatuur - MARGE:
                return Besluit.STOP, "op_temperatuur"
            if self.afname_sinds is not None and w.nu - self.afname_sinds >= STOP_NA:
                return Besluit.STOP, "geen_overschot"
            if w.nu - lopend_sinds >= MAX_DUUR:
                return Besluit.STOP, "max_duur"
            return Besluit.GEEN, ""
        if laatste_dag == w.nu.date():
            return Besluit.GEEN, "vandaag_al"
        if w.legionella:
            return Besluit.GEEN, "legionellarun"
        if w.auto_voorrang:
            return Besluit.GEEN, "auto"
        if w.boiler is None or w.boiler > self.start_grens:
            return Besluit.GEEN, "boiler_warm"
        if self.overschot_sinds is None or w.nu - self.overschot_sinds < START_NA:
            # Te weinig voor de boiler; laadt de auto ermee, dan zeggen we dat.
            if (w.auto_zon_w or 0.0) >= AUTO_LAADT_W:
                return Besluit.GEEN, "auto_laadt"
            return Besluit.GEEN, "geen_overschot"
        self.overschot_sinds = None
        return Besluit.START, ""
