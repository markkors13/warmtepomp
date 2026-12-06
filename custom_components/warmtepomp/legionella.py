"""Planning van legionellaruns.

Pure Python zonder Home Assistant. Start- en eindtijden zijn lokale
kloktijden die per datum worden omgerekend, zodat een zomertijdwissel
klopt. Vergelijkingen gebeuren in UTC.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import Any

DAGNAMEN = ("ma", "di", "wo", "do", "vr", "za", "zo")

MIN_TEMPERATUUR = 50
MAX_TEMPERATUUR = 75


def dagen_label(dagen: frozenset[int] | set[int] | tuple[int, ...]) -> str:
    """Korte omschrijving van weekdagen (0 = maandag): "ma–vr", "zo", "di, za"."""
    gekozen = sorted(set(dagen))
    if not gekozen:
        return "geen dagen"
    if len(gekozen) == 7:
        return "elke dag"
    if len(gekozen) >= 3 and gekozen == list(range(gekozen[0], gekozen[-1] + 1)):
        return f"{DAGNAMEN[gekozen[0]]}–{DAGNAMEN[gekozen[-1]]}"
    return ", ".join(DAGNAMEN[dag] for dag in gekozen)


@dataclass(frozen=True, slots=True)
class LegionellaRun:
    """Terugkerende run op gekozen weekdagen (0 = maandag … 6 = zondag).

    Een eindtijd op of vóór de starttijd loopt door tot de volgende dag.
    """

    id: str
    dagen: frozenset[int]
    start: time
    einde: time
    temperatuur: int
    actief: bool = True

    @property
    def label(self) -> str:
        return dagen_label(self.dagen)

    @property
    def duur(self) -> timedelta:
        begin = datetime.combine(datetime(2000, 1, 1), self.start)
        eind = datetime.combine(datetime(2000, 1, 1), self.einde)
        if eind <= begin:
            eind += timedelta(days=1)
        return eind - begin

    def naar_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "dagen": sorted(self.dagen),
            "start": self.start.strftime("%H:%M"),
            "einde": self.einde.strftime("%H:%M"),
            "temperatuur": self.temperatuur,
            "actief": self.actief,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any]) -> LegionellaRun | None:
        try:
            dagen = frozenset(int(dag) for dag in data["dagen"])
            if not dagen or not dagen <= set(range(7)):
                return None
            start = time.fromisoformat(data["start"])
            einde = time.fromisoformat(data["einde"])
            if start == einde:
                return None
            return cls(
                id=str(data["id"]),
                dagen=dagen,
                start=start,
                einde=einde,
                temperatuur=int(data["temperatuur"]),
                actief=bool(data.get("actief", True)),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class Periode:
    """Eén concreet tijdvak van een run."""

    run_id: str
    start: datetime
    einde: datetime
    temperatuur: int


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def _periode(run: LegionellaRun, datum, tijdzone: tzinfo) -> Periode:
    start = datetime.combine(datum, run.start, tzinfo=tijdzone)
    einddatum = datum if run.einde > run.start else datum + timedelta(days=1)
    einde = datetime.combine(einddatum, run.einde, tzinfo=tijdzone)
    return Periode(run.id, start, einde, run.temperatuur)


def _perioden(
    nu: datetime, runs: Sequence[LegionellaRun], tijdzone: tzinfo, horizon_dagen: int
):
    """Alle perioden van actieve runs die gisteren t/m de horizon beginnen."""
    vandaag = nu.astimezone(tijdzone).date()
    for run in runs:
        if not run.actief:
            continue
        for dag in range(-1, horizon_dagen):
            datum = vandaag + timedelta(days=dag)
            if datum.weekday() in run.dagen:
                yield _periode(run, datum, tijdzone)


def lopende_periode(
    nu: datetime, runs: Sequence[LegionellaRun], tijdzone: tzinfo
) -> Periode | None:
    """De periode waarin `nu` valt; bij overlap die met de hoogste temperatuur."""
    nu_utc = _utc(nu)
    lopend = [
        periode
        for periode in _perioden(nu, runs, tijdzone, 1)
        if _utc(periode.start) <= nu_utc < _utc(periode.einde)
    ]
    if not lopend:
        return None
    return max(lopend, key=lambda p: (p.temperatuur, _utc(p.einde)))


def volgende_periode(
    nu: datetime, runs: Sequence[LegionellaRun], tijdzone: tzinfo, horizon_dagen: int = 8
) -> Periode | None:
    """De eerstvolgende periode die na `nu` begint."""
    nu_utc = _utc(nu)
    komend = [
        periode
        for periode in _perioden(nu, runs, tijdzone, horizon_dagen)
        if _utc(periode.start) > nu_utc
    ]
    if not komend:
        return None
    return min(komend, key=lambda p: _utc(p.start))
