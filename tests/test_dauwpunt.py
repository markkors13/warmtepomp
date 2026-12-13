"""Dauwpunt uit temperatuur en luchtvochtigheid."""

from __future__ import annotations

import pytest

from custom_components.warmtepomp.dauwpunt import dauwpunt


def test_woonkamer():
    # 13-12-2026: 21,1 °C en 46 %; Thermal Comfort gaf 9,05 °C.
    assert dauwpunt(21.1, 46) == pytest.approx(9.05, abs=0.1)


def test_verzadigd_is_de_temperatuur_zelf():
    assert dauwpunt(15.0, 100) == pytest.approx(15.0)


def test_droger_is_lager():
    assert dauwpunt(20.0, 30) < dauwpunt(20.0, 60) < 20.0


@pytest.mark.parametrize(
    ("temperatuur", "vochtigheid"),
    [(None, 50), (20.0, None), (20.0, 0), (20.0, -5), (20.0, 101)],
)
def test_ongeldige_invoer(temperatuur, vochtigheid):
    assert dauwpunt(temperatuur, vochtigheid) is None
