from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.warmtepomp.prognose import (
    lees_temperaturen,
    lees_zon,
    temperatuur_op,
    verwacht_overschot_w,
    zon_op,
)
from custom_components.warmtepomp.zonnebuffer import haalbaar_doel, opwarmtijd

AMS = ZoneInfo("Europe/Amsterdam")


def _reeks(start, waarden):
    return [
        {"period_start": (start + timedelta(minutes=30 * i)).isoformat(), "pv_estimate": kw}
        for i, kw in enumerate(waarden)
    ]


def test_lees_zon_en_zon_op():
    start = datetime(2026, 6, 1, 12, 0, tzinfo=AMS)
    zon = lees_zon([_reeks(start, [4.0, 3.0]), None, _reeks(start, [4.0])])
    assert [p.kw for p in zon] == [4.0, 3.0]
    assert zon_op(zon, start + timedelta(minutes=45)) == 3.0
    assert zon_op(zon, start + timedelta(hours=2)) is None


def test_temperatuur_tussen_uren():
    punten = lees_temperaturen(
        [
            {"datetime": "2026-12-22T12:00:00+00:00", "temperature": 4.0},
            {"datetime": "2026-12-22T13:00:00+00:00", "temperature": 6.0},
            {"datetime": "kapot", "temperature": 1},
        ]
    )
    assert len(punten) == 2
    moment = datetime.fromisoformat("2026-12-22T12:30:00+00:00")
    assert temperatuur_op(punten, moment) == 5.0
    assert temperatuur_op(punten, moment + timedelta(hours=5)) is None


def test_verwacht_overschot_volgt_verloop():
    # Nu 3 kW teruglevering bij 5 kW zon; over een halfuur nog maar 2 kW zon.
    start = datetime(2026, 10, 1, 15, 0, tzinfo=AMS)
    zon = lees_zon([_reeks(start, [5.0, 2.0])])
    assert verwacht_overschot_w(zon, start, start + timedelta(minutes=30), 3000) == 3000
    assert verwacht_overschot_w(zon, start, start + timedelta(hours=1), 3000) == 1500
    # Buiten de voorspelling: onbekend.
    assert verwacht_overschot_w(zon, start, start + timedelta(hours=2), 3000) is None


def test_opwarmtijd():
    assert opwarmtijd(50, 60) == timedelta(minutes=50)
    assert opwarmtijd(59, 60) == timedelta(minutes=15)


def test_haalbaar_doel():
    def verwachting(drempel_duur):
        # Genoeg overschot voor 50 minuten, niet voor 75.
        return lambda duur: 3000 if duur <= drempel_duur else 1000

    lang = verwachting(timedelta(hours=3))
    kort = verwachting(timedelta(minutes=50))
    assert haalbaar_doel([65, 60], 50, lang, 2500) == 65
    assert haalbaar_doel([65, 60], 50, kort, 2500) == 60
    assert haalbaar_doel([65, 60], 50, verwachting(timedelta(minutes=10)), 2500) is None
    # Boiler 55 °C: voor 60 te warm om te laden (hysterese 8), alleen 65 telt.
    assert haalbaar_doel([65, 60], 55, kort, 2500) == 65
    assert haalbaar_doel([65, 60], 55, verwachting(timedelta(minutes=40)), 2500) is None
    # Zonder voorspelling: gewoon het hoogste doel.
    assert haalbaar_doel([65, 60], 50, lambda duur: None, 2500) == 65
