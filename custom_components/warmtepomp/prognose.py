"""Voorspellingen voor de planning: zonnestroom (Solcast) en buitentemperatuur.

Pure Python zonder Home Assistant. Het lezen van `detailedForecast` volgt de
Laadplanner (zonprognose.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

# Lengte van een Solcast-periode als die niet uit de reeks volgt.
STANDAARD_PERIODE = timedelta(minutes=30)
# Een temperatuur uit de uurverwachting geldt hooguit zo ver van zijn uur.
TEMPERATUUR_BEREIK = timedelta(minutes=90)


@dataclass(frozen=True, slots=True)
class ZonPeriode:
    """Gemiddeld PV-vermogen (kW) vanaf `start`, voor `duur`."""

    start: datetime
    duur: timedelta
    kw: float

    @property
    def einde(self) -> datetime:
        return self.start + self.duur


def _tijd(waarde: Any) -> datetime | None:
    if isinstance(waarde, datetime):
        moment = waarde
    elif isinstance(waarde, str):
        try:
            moment = datetime.fromisoformat(waarde)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC)


def lees_zon(
    reeksen: Iterable[Sequence[Mapping[str, Any]] | None], schatting: str = "pv_estimate"
) -> list[ZonPeriode]:
    """Zet `detailedForecast`-attributen (vandaag, morgen, …) om naar perioden.

    Dubbele starttijden tellen één keer; de duur volgt uit de afstand tot de
    volgende periode (standaard 30 min).
    """
    punten: dict[datetime, float] = {}
    for reeks in reeksen:
        for item in reeks or ():
            if not isinstance(item, Mapping):
                continue
            start = _tijd(item.get("period_start"))
            waarde = item.get(schatting, item.get("pv_estimate"))
            if start is None or waarde is None:
                continue
            try:
                punten[start] = max(float(waarde), 0.0)
            except (TypeError, ValueError):
                continue
    starts = sorted(punten)
    perioden = []
    for i, start in enumerate(starts):
        duur = STANDAARD_PERIODE
        if i + 1 < len(starts) and starts[i + 1] - start <= STANDAARD_PERIODE:
            duur = starts[i + 1] - start
        perioden.append(ZonPeriode(start, duur, punten[start]))
    return perioden


def zon_op(zon: Sequence[ZonPeriode], moment: datetime) -> float | None:
    """Voorspeld PV-vermogen (kW) op `moment`, of None buiten de voorspelling."""
    moment = moment.astimezone(UTC)
    for periode in zon:
        if periode.start <= moment < periode.einde:
            return periode.kw
    return None


def lees_temperaturen(verwachting: Iterable[Mapping[str, Any]] | None) -> list[tuple[datetime, float]]:
    """Uurverwachting (weather.get_forecasts) naar (moment, °C), op tijd gesorteerd."""
    punten = []
    for item in verwachting or ():
        if not isinstance(item, Mapping):
            continue
        moment = _tijd(item.get("datetime"))
        try:
            temperatuur = float(item.get("temperature"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if moment is not None:
            punten.append((moment, temperatuur))
    return sorted(punten)


def temperatuur_op(punten: Sequence[tuple[datetime, float]], moment: datetime) -> float | None:
    """Temperatuur op `moment`: lineair tussen de twee omliggende uren."""
    moment = moment.astimezone(UTC)
    vorige: tuple[datetime, float] | None = None
    for punt in punten:
        if punt[0] >= moment:
            if vorige is None:
                return punt[1] if punt[0] - moment <= TEMPERATUUR_BEREIK else None
            deel = (moment - vorige[0]) / (punt[0] - vorige[0])
            return vorige[1] + (punt[1] - vorige[1]) * deel
        vorige = punt
    if vorige is not None and moment - vorige[0] <= TEMPERATUUR_BEREIK:
        return vorige[1]
    return None


def verwacht_overschot_w(
    zon: Sequence[ZonPeriode],
    nu: datetime,
    tot: datetime,
    overschot_nu_w: float,
) -> float | None:
    """Gemiddeld overschot tussen nu en `tot`, uitgaande van het gemeten
    overschot nu plus de verandering in voorspelde opbrengst. Zo telt het
    echte huisverbruik mee en levert de voorspelling alleen het verloop.

    None als de voorspelling nu of een deel van de periode niet dekt.
    """
    basis = zon_op(zon, nu)
    if basis is None:
        return None
    van, tot = nu.astimezone(UTC), tot.astimezone(UTC)
    if tot <= van:
        return overschot_nu_w
    totaal = 0.0
    gedekt = timedelta(0)
    for periode in zon:
        begin = max(periode.start, van)
        einde = min(periode.einde, tot)
        if einde <= begin:
            continue
        gedekt += einde - begin
        totaal += (periode.kw - basis) * 1000 * (einde - begin).total_seconds()
    if gedekt < tot - van:
        return None
    return overschot_nu_w + totaal / (tot - van).total_seconds()
