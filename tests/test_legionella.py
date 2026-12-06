from datetime import datetime, time
from zoneinfo import ZoneInfo

from custom_components.warmtepomp.legionella import (
    LegionellaRun,
    dagen_label,
    lopende_periode,
    volgende_periode,
)

AMS = ZoneInfo("Europe/Amsterdam")
ZONDAG = LegionellaRun("a", frozenset({6}), time(16, 0), time(17, 30), 65)


def test_dagen_label():
    assert dagen_label({6}) == "zo"
    assert dagen_label({0, 1, 2, 3, 4}) == "ma–vr"
    assert dagen_label({1, 5}) == "di, za"
    assert dagen_label(set(range(7))) == "elke dag"


def test_volgende_periode_zelfde_dag():
    nu = datetime(2026, 12, 6, 12, 0, tzinfo=AMS)  # zondag
    periode = volgende_periode(nu, [ZONDAG], AMS)
    assert periode.start == datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    assert periode.einde == datetime(2026, 12, 6, 17, 30, tzinfo=AMS)
    assert periode.temperatuur == 65


def test_volgende_periode_volgende_week():
    nu = datetime(2026, 12, 6, 18, 0, tzinfo=AMS)
    periode = volgende_periode(nu, [ZONDAG], AMS)
    assert periode.start == datetime(2026, 12, 13, 16, 0, tzinfo=AMS)


def test_lopende_periode():
    assert lopende_periode(datetime(2026, 12, 6, 15, 59, tzinfo=AMS), [ZONDAG], AMS) is None
    lopend = lopende_periode(datetime(2026, 12, 6, 16, 0, tzinfo=AMS), [ZONDAG], AMS)
    assert lopend is not None and lopend.run_id == "a"
    assert lopende_periode(datetime(2026, 12, 6, 17, 30, tzinfo=AMS), [ZONDAG], AMS) is None


def test_inactieve_run_telt_niet():
    uit = LegionellaRun("a", frozenset({6}), time(16, 0), time(17, 30), 65, actief=False)
    nu = datetime(2026, 12, 6, 16, 30, tzinfo=AMS)
    assert lopende_periode(nu, [uit], AMS) is None
    assert volgende_periode(nu, [uit], AMS) is None


def test_run_over_middernacht():
    nacht = LegionellaRun("n", frozenset({5}), time(23, 0), time(2, 0), 60)  # za
    lopend = lopende_periode(datetime(2026, 12, 6, 1, 0, tzinfo=AMS), [nacht], AMS)
    assert lopend is not None
    assert lopend.einde == datetime(2026, 12, 6, 2, 0, tzinfo=AMS)
    assert nacht.duur.total_seconds() == 3 * 3600


def test_overlap_kiest_hoogste_temperatuur():
    hoog = LegionellaRun("h", frozenset({6}), time(16, 30), time(17, 0), 70)
    lopend = lopende_periode(datetime(2026, 12, 6, 16, 45, tzinfo=AMS), [ZONDAG, hoog], AMS)
    assert lopend.run_id == "h"


def test_zomertijd():
    # 29 maart 2026: klok van 02:00 naar 03:00. Run om 04:00 blijft 04:00 lokaal.
    run = LegionellaRun("z", frozenset({6}), time(4, 0), time(5, 0), 60)
    periode = volgende_periode(datetime(2026, 3, 29, 0, 0, tzinfo=AMS), [run], AMS)
    assert periode.start.utcoffset().total_seconds() == 7200
    assert periode.start.hour == 4


def test_van_dict_ongeldig():
    assert LegionellaRun.van_dict({"id": "x", "dagen": [], "start": "16:00", "einde": "17:00", "temperatuur": 65}) is None
    assert LegionellaRun.van_dict({"id": "x", "dagen": [6], "start": "16:00", "einde": "16:00", "temperatuur": 65}) is None
    run = LegionellaRun.van_dict(ZONDAG.naar_dict())
    assert run == ZONDAG
