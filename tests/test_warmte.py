"""Warmte- en stroomtellers voor de eigen COP."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.warmtepomp.warmte import (
    MAX_GAT,
    Meting,
    Tellers,
    WATT_PER_LH_K,
    soort_van,
)

T0 = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


def meting(minuut: float, **waarden) -> Meting:
    basis = {
        "vermogen_w": 960.0,
        "doorstroming_lh": 1105.0,
        "aanvoer": 28.06,
        "retour": 24.0,
        "status": "Heating: Compressor active",
        "compressor": 40.0,
    }
    basis.update(waarden)
    return Meting(moment=T0 + timedelta(minutes=minuut), **basis)


def test_warmte_uit_doorstroming():
    # Meting van 11-12-2026 10:12: 1105 l/h, ΔT 4,06 K → ongeveer 5,2 kW.
    assert meting(0).warmte_w == pytest.approx(1105 * 4.06 * WATT_PER_LH_K)
    assert meting(0).warmte_w == pytest.approx(5184, rel=0.01)


def test_stilstand_geeft_geen_warmte():
    # Pomp draait, compressor niet: ΔT van 0,2 K is sensorafwijking.
    m = meting(0, compressor=0.0, vermogen_w=34.0, aanvoer=23.56, retour=23.4)
    assert m.warmte_w == 0.0


def test_zonder_toerental_telt_vermogen():
    assert meting(0, compressor=None).draait
    assert not meting(0, compressor=None, vermogen_w=34.0).draait


def test_soorten():
    assert soort_van("Warm Water: Compressor active") == "warm_water"
    assert soort_van("Cooling: Compressor active") == "koelen"
    assert soort_van("Heating: Compressor shutdown") == "verwarming"
    assert soort_van("Standby") == "verwarming"
    assert soort_van(None) == "verwarming"


def test_koelen_telt_onttrokken_warmte():
    m = meting(0, status="Cooling: Compressor active", aanvoer=18.0, retour=21.0)
    assert m.warmte_w == pytest.approx(1105 * 3.0 * WATT_PER_LH_K)


def test_optellen_en_cop():
    tellers = Tellers()
    for minuut in range(0, 61):
        tellers.verwerk(meting(minuut))
    assert tellers.stroom["verwarming"] == pytest.approx(0.96)
    assert tellers.warmte["verwarming"] == pytest.approx(5.184, rel=0.01)
    cop = tellers.warmte["verwarming"] / tellers.stroom["verwarming"]
    assert cop == pytest.approx(5.4, abs=0.05)


def test_stand_by_telt_als_stroom_zonder_warmte():
    tellers = Tellers()
    tellers.verwerk(meting(0, compressor=0.0, vermogen_w=34.0))
    tellers.verwerk(meting(60, compressor=0.0, vermogen_w=34.0))
    # 60 minuten is langer dan MAX_GAT: niets.
    assert tellers.stroom["verwarming"] == 0.0
    for minuut in range(61, 121):
        tellers.verwerk(meting(minuut, compressor=0.0, vermogen_w=34.0))
    assert tellers.stroom["verwarming"] == pytest.approx(0.034)
    assert tellers.warmte["verwarming"] == 0.0


def test_gat_en_onbekend_tellen_niet():
    tellers = Tellers()
    tellers.verwerk(meting(0))
    gat = MAX_GAT.total_seconds() / 60 + 1
    assert not tellers.verwerk(meting(gat))
    assert tellers.verwerk(meting(gat + 1, doorstroming_lh=None))
    # Het stuk ná de meting zonder doorstroming telt niet.
    assert not tellers.verwerk(meting(gat + 2))
    # Alleen de ene geldige minuut (960 W) staat erin.
    assert tellers.stroom["verwarming"] == pytest.approx(0.016)
    assert tellers.warmte["verwarming"] == pytest.approx(5.184 / 60, rel=0.01)


def test_soort_van_het_vorige_stuk():
    tellers = Tellers()
    tellers.verwerk(meting(0, status="Warm Water: Compressor active"))
    tellers.verwerk(meting(1, status="Heating: Compressor active"))
    assert tellers.stroom["warm_water"] == pytest.approx(0.016)
    assert tellers.stroom["verwarming"] == 0.0


def test_opslaan_en_laden():
    tellers = Tellers()
    tellers.verwerk(meting(0))
    tellers.verwerk(meting(1))
    terug = Tellers.van_dict(tellers.naar_dict())
    assert terug.warmte == tellers.warmte
    assert terug.stroom == tellers.stroom
    assert Tellers.van_dict(None).stroom["koelen"] == 0.0
    assert Tellers.van_dict({"stroom": {"verwarming": "kapot"}}).stroom["verwarming"] == 0.0
