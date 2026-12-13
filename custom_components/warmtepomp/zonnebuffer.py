"""Zonnebuffer: boiler extra opwarmen op zonnestroom die over is.

Pure logica zonder Home Assistant, zodat ze los te testen is. Het beheer geeft
elke halve minuut een waarneming; deze module zegt of de buffer moet starten
of stoppen.

De auto gaat voor: zolang hij aan de laadpaal hangt en nog niet op zijn
laaddoel is, is het overschot voor de auto.
"""

from __future__ import annotations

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
# De auto geldt als vol als hij minder dan dit onder zijn laaddoel zit.
AUTO_VOL_MARGE = 1.0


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


def auto_heeft_voorrang(
    laadplanner_bekend: bool,
    aangesloten: bool | None,
    gast: bool,
    laadstand: float | None,
    laaddoel: float | None,
) -> bool:
    """Gaat de auto voor? Bij twijfel wel.

    laadplanner_bekend: de rol is ingevuld. Zonder Laadplanner geen voorrang.
    aangesloten: None als de Laadplanner niet beschikbaar is.
    """
    if not laadplanner_bekend:
        return False
    if aangesloten is None:
        return True
    if not aangesloten:
        return False
    if gast or laadstand is None or laaddoel is None:
        return True
    return laadstand < laaddoel - AUTO_VOL_MARGE


class Zonnebuffer:
    """Houdt bij hoe lang er overschot of afname is en besluit."""

    def __init__(self, temperatuur: float, overschot_w: float) -> None:
        self.temperatuur = temperatuur
        self.overschot_w = overschot_w
        self.overschot_sinds: datetime | None = None
        self.afname_sinds: datetime | None = None

    @property
    def start_grens(self) -> float:
        """Hoogste boilertemperatuur waarbij de warmtepomp nog gaat laden."""
        return self.temperatuur - HYSTERESE

    def _bijhouden(self, w: Waarneming) -> None:
        if w.net_w is not None and w.net_w <= -self.overschot_w:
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
            return Besluit.GEEN, "geen_overschot"
        self.overschot_sinds = None
        return Besluit.START, ""
