from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from custom_components.warmtepomp.legionella import (
    Instellingen,
    buffer_doel,
    cop,
    dagen_sinds,
    is_heet,
    kies_blok,
    venster,
)
from custom_components.warmtepomp.prognose import ZonPeriode

AMS = ZoneInfo("Europe/Amsterdam")
STD = Instellingen()
# Laatste hete periode: zondag 20 december, einde van de run.
LAATSTE = datetime(2026, 12, 20, 18, 0, tzinfo=AMS)


def _zon(per_dag: dict[date, float], van=time(9, 0), tot=time(16, 0)):
    """Halfuurperioden met een vast vermogen overdag, 0 kW daarbuiten."""
    perioden = []
    for dag in sorted(per_dag):
        moment = datetime.combine(dag, time(0, 0), tzinfo=AMS)
        for _ in range(48):
            kw = per_dag[dag] if van <= moment.time() < tot else 0.0
            perioden.append(ZonPeriode(moment, timedelta(minutes=30), kw))
            moment += timedelta(minutes=30)
    return perioden


def _week(kw=0.3, **uitzonderingen):
    dagen = {date(2026, 12, 22) + timedelta(days=i): kw for i in range(7)}
    for naam, waarde in uitzonderingen.items():
        dagen[date(2026, 12, int(naam[1:]))] = waarde
    return dagen


def _geen_weer(_):
    return None


def test_instellingen_van_oude_runs():
    runs = [{"id": "zondag", "dagen": [6], "start": "16:00", "einde": "18:00", "temperatuur": 65, "actief": True}]
    inst = Instellingen.van_oude_runs(runs)
    assert inst.duur_min == 120 and inst.temperatuur == 65 and inst.actief
    assert inst.interval_dagen == 7 and inst.venster_dagen == 3
    assert Instellingen.van_oude_runs([]) == Instellingen()


def test_instellingen_begrensd():
    inst = Instellingen.van_dict({"interval_dagen": 5, "venster_dagen": 9, "duur_min": 10, "temperatuur": 90})
    assert inst.venster_dagen == 4 and inst.duur_min == 30 and inst.temperatuur == 75


def test_is_heet():
    assert is_heet(64.0, STD) and is_heet(65.5, STD)
    assert not is_heet(63.5, STD) and not is_heet(None, STD)


def test_venster_en_dagen():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)
    assert venster(nu, LAATSTE, STD, AMS) == (date(2026, 12, 23), date(2026, 12, 27))
    assert dagen_sinds(nu, LAATSTE, AMS) == 2
    # Te laat (HA stond uit): vandaag.
    assert venster(nu, datetime(2026, 12, 1, 12, 0, tzinfo=AMS), STD, AMS)[1] == date(2026, 12, 22)
    # Nog nooit heet: vandaag of morgen.
    assert venster(nu, None, STD, AMS) == (date(2026, 12, 22), date(2026, 12, 23))


def test_buffer_doel_schaalt_mee():
    def doel(dag, inst=STD):
        return buffer_doel(datetime(2026, 12, dag, 12, 0, tzinfo=AMS), LAATSTE, inst, 60, AMS)

    assert doel(21) == 60  # 1 dag na de run
    assert doel(22) == 60
    assert doel(23) == 65  # vanaf dag 3: runtemperatuur
    assert doel(23, Instellingen(actief=False)) == 60
    assert buffer_doel(datetime(2026, 12, 22, tzinfo=AMS), None, STD, 60, AMS) == 65


def test_cop_stijgt_met_buitentemperatuur():
    assert cop(0) < cop(7) < cop(15)
    assert cop(7) == 2.4
    assert cop(None) == cop(7)
    assert cop(-30) == 1.5


def test_zonder_voorspelling_vast_tijdstip_op_laatste_dag():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, [], _geen_weer, AMS)
    assert keuze.bron == "vast"
    assert keuze.start == datetime(2026, 12, 27, 13, 0, tzinfo=AMS)
    assert keuze.einde == datetime(2026, 12, 27, 15, 0, tzinfo=AMS)


def test_weinig_zon_zo_laat_mogelijk():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, _zon(_week(0.5)), _geen_weer, AMS)
    assert keuze.bron == "prognose"
    assert keuze.start.date() == date(2026, 12, 27)
    # Nooit vóór het venster.
    assert keuze.start >= datetime(2026, 12, 23, 0, 0, tzinfo=AMS)


def test_veel_zon_eerder_draaien():
    # Op 24 december 3 kW zon: de run draait bijna helemaal op zon.
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, _zon(_week(0.3, d24=3.0)), _geen_weer, AMS)
    assert keuze.start.date() == date(2026, 12, 24)
    assert keuze.zon_kwh > 2.5


def test_alleen_overdag():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, _zon(_week(0.5)), _geen_weer, AMS)
    lokaal = keuze.start.astimezone(AMS)
    assert time(9, 0) <= lokaal.time() and keuze.einde.astimezone(AMS).time() <= time(16, 0)


def test_warmste_blok_wint_bij_gelijke_zon():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)

    def buiten(moment):
        # 's Middags (12–14 uur) 6 graden warmer.
        return 10.0 if 12 <= moment.astimezone(AMS).hour < 14 else 4.0

    keuze = kies_blok(nu, LAATSTE, STD, 50, _zon(_week(0.5)), buiten, AMS)
    assert keuze.start == datetime(2026, 12, 27, 12, 0, tzinfo=AMS)
    assert keuze.buiten == 10.0


def test_warmere_dag_eerder_alleen_bij_groot_verschil():
    nu = datetime(2026, 12, 22, 9, 0, tzinfo=AMS)

    def buiten(moment):
        return 12.0 if moment.astimezone(AMS).date() == date(2026, 12, 26) else 0.0

    # Dag 6 is 12 graden warmer dan dag 7: dat weegt op tegen de kortere cyclus.
    keuze = kies_blok(nu, LAATSTE, STD, 50, _zon(_week(0.5)), buiten, AMS)
    assert keuze.start.date() == date(2026, 12, 26)


def test_geen_daglicht_meer_dan_volgende_dag():
    # Laatste dag, 17:00: geen zon meer vandaag, dus morgen overdag.
    nu = datetime(2026, 12, 27, 17, 0, tzinfo=AMS)
    zon = _zon({date(2026, 12, 27): 0.5, date(2026, 12, 28): 0.5})
    keuze = kies_blok(nu, LAATSTE, STD, 50, zon, _geen_weer, AMS)
    assert keuze.start.date() == date(2026, 12, 28)


def test_vast_tijdstip_voorbij_dan_meteen():
    nu = datetime(2026, 12, 27, 17, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, [], _geen_weer, AMS)
    assert keuze.start == nu


def test_niet_voor_na_stoppen():
    nu = datetime(2026, 12, 27, 10, 0, tzinfo=AMS)
    zon = _zon({date(2026, 12, 27): 0.5, date(2026, 12, 28): 0.5})
    morgen = datetime(2026, 12, 28, 0, 0, tzinfo=AMS)
    keuze = kies_blok(nu, LAATSTE, STD, 50, zon, _geen_weer, AMS, niet_voor=morgen)
    assert keuze.start.date() == date(2026, 12, 28)
