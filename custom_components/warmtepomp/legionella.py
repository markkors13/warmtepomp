"""Planning van legionellaruns: rollend, na de laatste hete periode.

Pure Python zonder Home Assistant.

De boiler moet minstens eens per `interval_dagen` (kalenderdagen) op
runtemperatuur komen. Een hete periode is elk moment waarop de boilersensor de
runtemperatuur haalt (min GEHAALD_MARGE): door een run, de zonnebuffer of
anders. Vanaf `venster_dagen` na de laatste hete periode:

- gaat de zonnebuffer naar de runtemperatuur in plaats van zijn eigen
  temperatuur (zie `buffer_doel`);
- reserveert de planner een run in het blok dat per dag cyclus de minste
  netstroom kost (zie `kies_blok`). Uiterlijk op dag `interval_dagen` draait hij.

Netstroom per dag cyclus = (stroom voor de run − zonnestroom in het blok)
gedeeld door de dagen sinds de laatste hete periode. Een latere run verlengt de
cyclus (minder runs per jaar); een zonnig of warm blok maakt de run zuiniger.
De stroom voor de run hangt af van de buitentemperatuur (COP).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from .prognose import ZonPeriode

MIN_TEMPERATUUR = 55
MAX_TEMPERATUUR = 75

# Marge voor "gehaald": de boilersensor rondt af en schommelt.
GEHAALD_MARGE = 1.0

# Warmte om de boiler (400 l) 1 °C op te warmen: 400 × 1,163 Wh.
VAT_KWH_PER_GRAAD = 0.465
# Extra warmte tijdens een run: vasthouden op temperatuur en leidingen.
RUN_EXTRA_KWH = 1.0

# Hoeveel warmte de warmtepomp per kWh stroom levert bij een boiler van ~65 °C,
# als functie van de buitentemperatuur. Schatting; gemeten runs bevestigen
# ~3,5 kWh stroom per run bij 5–8 °C buiten.
COP_BIJ_7_GRADEN = 2.4
COP_PER_GRAAD = 0.05
COP_MIN = 1.5
COP_MAX = 4.0
# Zonder weersverwachting.
STANDAARD_BUITEN = 7.0

# Wat het huis zelf gebruikt van de zonnestroom (kW), net als in de Laadplanner.
HUISVERBRUIK_KW = 0.4

# Zonder zonvoorspelling draait de run op de laatste dag om dit tijdstip.
VAST_TIJDSTIP = time(13, 0)

# Stappen waarin de planner een starttijd kiest.
STAP = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class Instellingen:
    """Wat de gebruiker instelt in het paneel."""

    actief: bool = True
    interval_dagen: int = 7
    venster_dagen: int = 3
    duur_min: int = 120
    temperatuur: int = 65

    @property
    def duur(self) -> timedelta:
        return timedelta(minutes=self.duur_min)

    def naar_dict(self) -> dict[str, Any]:
        return {
            "actief": self.actief,
            "interval_dagen": self.interval_dagen,
            "venster_dagen": self.venster_dagen,
            "duur_min": self.duur_min,
            "temperatuur": self.temperatuur,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any] | None) -> Instellingen:
        standaard = cls()
        if not isinstance(data, dict):
            return standaard
        try:
            interval = int(data.get("interval_dagen", standaard.interval_dagen))
            venster = int(data.get("venster_dagen", standaard.venster_dagen))
            duur = int(data.get("duur_min", standaard.duur_min))
            temperatuur = int(data.get("temperatuur", standaard.temperatuur))
        except (TypeError, ValueError):
            return standaard
        interval = min(max(interval, 1), 14)
        return cls(
            actief=bool(data.get("actief", True)),
            interval_dagen=interval,
            venster_dagen=min(max(venster, 0), interval - 1),
            duur_min=min(max(duur, 30), 240),
            temperatuur=min(max(temperatuur, MIN_TEMPERATUUR), MAX_TEMPERATUUR),
        )

    @classmethod
    def van_oude_runs(cls, runs: Sequence[dict[str, Any]]) -> Instellingen:
        """Overgang van het weekschema: temperatuur en duur van de eerste run."""
        for run in runs:
            try:
                start = datetime.combine(date(2000, 1, 1), time.fromisoformat(run["start"]))
                einde = datetime.combine(date(2000, 1, 1), time.fromisoformat(run["einde"]))
                if einde <= start:
                    einde += timedelta(days=1)
                return cls.van_dict(
                    {
                        "actief": any(r.get("actief", True) for r in runs),
                        "temperatuur": run["temperatuur"],
                        "duur_min": int((einde - start).total_seconds() // 60),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
        return cls()


@dataclass(frozen=True, slots=True)
class Periode:
    """Eén concreet tijdvak van een run."""

    run_id: str
    start: datetime
    einde: datetime
    temperatuur: int


@dataclass(frozen=True, slots=True)
class Keuze:
    """Het gekozen blok voor de run, met de verwachting erbij."""

    start: datetime
    einde: datetime
    stroom_kwh: float
    zon_kwh: float
    buiten: float | None
    # "prognose": gekozen op voorspelling; "vast": geen voorspelling, vast tijdstip.
    bron: str

    @property
    def net_kwh(self) -> float:
        return max(self.stroom_kwh - self.zon_kwh, 0.0)


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def _dagstart(dag: date, tijdzone: tzinfo) -> datetime:
    return datetime.combine(dag, time(0, 0), tzinfo=tijdzone)


def is_heet(temperatuur: float | None, instellingen: Instellingen) -> bool:
    """Haalt de boiler nu de runtemperatuur?"""
    return temperatuur is not None and temperatuur >= instellingen.temperatuur - GEHAALD_MARGE


def dagen_sinds(nu: datetime, laatste: datetime | None, tijdzone: tzinfo) -> int | None:
    """Kalenderdagen sinds de laatste hete periode (0 = vandaag)."""
    if laatste is None:
        return None
    return (nu.astimezone(tijdzone).date() - laatste.astimezone(tijdzone).date()).days


def venster(
    nu: datetime, laatste: datetime | None, instellingen: Instellingen, tijdzone: tzinfo
) -> tuple[date, date]:
    """Eerste en laatste dag waarop de run mag draaien.

    Zonder bekende hete periode: vandaag of morgen. Is de laatste dag al
    voorbij (HA stond uit, run mislukt), dan vandaag.
    """
    vandaag = nu.astimezone(tijdzone).date()
    if laatste is None:
        return vandaag, vandaag + timedelta(days=1)
    basis = laatste.astimezone(tijdzone).date()
    eerste = basis + timedelta(days=instellingen.venster_dagen)
    uiterlijk = basis + timedelta(days=instellingen.interval_dagen)
    if uiterlijk < vandaag:
        uiterlijk = vandaag
    return min(eerste, uiterlijk), uiterlijk


def buffer_doel(
    nu: datetime,
    laatste: datetime | None,
    instellingen: Instellingen,
    eigen_temperatuur: float,
    tijdzone: tzinfo,
) -> float:
    """Temperatuur voor de zonnebuffer: in het venster de runtemperatuur, zodat
    een zonnige dag de run vervangt; anders zijn eigen temperatuur."""
    if not instellingen.actief:
        return eigen_temperatuur
    dagen = dagen_sinds(nu, laatste, tijdzone)
    if dagen is None or dagen >= instellingen.venster_dagen:
        return max(eigen_temperatuur, float(instellingen.temperatuur))
    return eigen_temperatuur


def cop(buiten: float | None) -> float:
    """Geschatte COP bij het opwarmen van de boiler naar runtemperatuur."""
    t = STANDAARD_BUITEN if buiten is None else buiten
    return min(max(COP_BIJ_7_GRADEN + COP_PER_GRAAD * (t - 7.0), COP_MIN), COP_MAX)


def run_warmte_kwh(instellingen: Instellingen, normale_temperatuur: float) -> float:
    """Warmte voor één run: van de normale temperatuur naar de runtemperatuur."""
    stijging = max(instellingen.temperatuur - normale_temperatuur, 0.0)
    return stijging * VAT_KWH_PER_GRAAD + RUN_EXTRA_KWH


def _zon_in_blok(
    zon: Sequence[ZonPeriode], start: datetime, einde: datetime, stroom_kw: float
) -> tuple[float, bool]:
    """kWh zon die de run kan gebruiken, en of het hele blok overdag valt
    (voorspelling dekt het blok en geeft overal opbrengst)."""
    van, tot = _utc(start), _utc(einde)
    totaal = 0.0
    gedekt = timedelta(0)
    overdag = True
    for periode in zon:
        begin = max(_utc(periode.start), van)
        eind = min(_utc(periode.einde), tot)
        if eind <= begin:
            continue
        gedekt += eind - begin
        if periode.kw <= 0:
            overdag = False
        uren = (eind - begin).total_seconds() / 3600
        totaal += min(max(periode.kw - HUISVERBRUIK_KW, 0.0), stroom_kw) * uren
    return totaal, overdag and gedekt >= (tot - van)


def _gemiddeld(
    buiten: Callable[[datetime], float | None], start: datetime, einde: datetime
) -> float | None:
    waarden = []
    moment = start
    while moment < einde:
        if (waarde := buiten(moment)) is not None:
            waarden.append(waarde)
        moment += STAP
    return sum(waarden) / len(waarden) if waarden else None


def bereken(
    start: datetime,
    instellingen: Instellingen,
    normale_temperatuur: float,
    zon: Sequence[ZonPeriode],
    buiten: Callable[[datetime], float | None],
    bron: str,
) -> tuple[Keuze, bool]:
    """Verwachting voor een run vanaf `start`; ook of het blok overdag valt."""
    einde = start + instellingen.duur
    temp = _gemiddeld(buiten, start, einde)
    stroom = run_warmte_kwh(instellingen, normale_temperatuur) / cop(temp)
    stroom_kw = stroom / (instellingen.duur_min / 60)
    zon_kwh, overdag = _zon_in_blok(zon, start, einde, stroom_kw)
    keuze = Keuze(start, einde, round(stroom, 2), round(min(zon_kwh, stroom), 2), temp, bron)
    return keuze, overdag


def _kandidaten(van: datetime, tot: datetime, duur: timedelta, tijdzone: tzinfo):
    """Starttijden op hele en halve uren tussen van en tot − duur."""
    lokaal = van.astimezone(tijdzone)
    start = lokaal.replace(minute=0, second=0, microsecond=0)
    while start < lokaal:
        start += STAP
    while start + duur <= tot:
        yield start
        start += STAP


def kies_blok(
    nu: datetime,
    laatste: datetime | None,
    instellingen: Instellingen,
    normale_temperatuur: float,
    zon: Sequence[ZonPeriode],
    buiten: Callable[[datetime], float | None],
    tijdzone: tzinfo,
    niet_voor: datetime | None = None,
) -> Keuze:
    """Kies het blok voor de volgende run.

    Alleen blokken die volgens de zonvoorspelling helemaal overdag vallen. Het
    blok met de minste netstroom per dag cyclus wint; bij gelijkspel het latere.
    Valt er niets te kiezen (geen voorspelling, of geen daglicht meer vóór het
    einde van de laatste dag), dan de volgende dag erbij; anders een vast
    tijdstip op de laatste dag (of meteen, als dat al voorbij is).
    """
    eerste, uiterlijk = venster(nu, laatste, instellingen, tijdzone)
    van = max(_utc(nu), _utc(_dagstart(eerste, tijdzone)))
    if niet_voor is not None:
        van = max(van, _utc(niet_voor))

    def beste(tot_dag: date) -> Keuze | None:
        tot = _dagstart(tot_dag + timedelta(days=1), tijdzone)
        winnaar: tuple[tuple[float, float], Keuze] | None = None
        for start in _kandidaten(van, tot, instellingen.duur, tijdzone):
            keuze, overdag = bereken(
                start, instellingen, normale_temperatuur, zon, buiten, "prognose"
            )
            if not overdag:
                continue
            dagen = (
                instellingen.interval_dagen
                if laatste is None
                else max((_utc(start) - _utc(laatste)).total_seconds() / 86400, 0.5)
            )
            sleutel = (round(keuze.net_kwh / dagen, 4), -_utc(start).timestamp())
            if winnaar is None or sleutel < winnaar[0]:
                winnaar = (sleutel, keuze)
        return None if winnaar is None else winnaar[1]

    if (keuze := beste(uiterlijk)) is not None:
        return keuze
    # Geen daglicht meer vóór het einde van de laatste dag: de volgende dag erbij.
    if (keuze := beste(uiterlijk + timedelta(days=1))) is not None:
        return keuze
    start = datetime.combine(uiterlijk, VAST_TIJDSTIP, tzinfo=tijdzone)
    if _utc(start) < van:
        start = van.astimezone(tijdzone).replace(second=0, microsecond=0)
    keuze, _ = bereken(start, instellingen, normale_temperatuur, zon, buiten, "vast")
    return keuze


