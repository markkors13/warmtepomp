"""Regels van de zonnebuffer."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.warmtepomp.zonnebuffer import (
    Besluit,
    Waarneming,
    Zonnebuffer,
    auto_heeft_voorrang,
)

AMS = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2027, 5, 1, 13, 0, tzinfo=AMS)


def _w(minuten, net=-3000, boiler=45, auto=False, legionella=False, auto_zon=None):
    return Waarneming(
        nu=T0 + timedelta(minutes=minuten),
        net_w=net,
        boiler=boiler,
        auto_voorrang=auto,
        legionella=legionella,
        auto_zon_w=auto_zon,
    )


def _reeks(buffer, waarnemingen, lopend_sinds=None, laatste_dag=None):
    besluit = None
    for w in waarnemingen:
        besluit = buffer.beoordeel(w, lopend_sinds, laatste_dag)
    return besluit


def test_start_na_tien_minuten_overschot():
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m) for m in range(0, 10)])[0] == Besluit.GEEN
    assert b.beoordeel(_w(10), None, None)[0] == Besluit.START


def test_onderbroken_overschot_begint_opnieuw():
    b = Zonnebuffer(60, 2500)
    _reeks(b, [_w(m) for m in range(0, 9)])
    b.beoordeel(_w(9, net=-1000), None, None)
    assert b.beoordeel(_w(12), None, None)[0] == Besluit.GEEN
    assert b.beoordeel(_w(22), None, None)[0] == Besluit.START


def test_geen_start_als_boiler_te_warm():
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, boiler=53) for m in range(0, 15)]) == (Besluit.GEEN, "boiler_warm")
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, boiler=52) for m in range(0, 11)])[0] == Besluit.START


def test_auto_en_legionella_gaan_voor():
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, auto=True) for m in range(0, 15)]) == (Besluit.GEEN, "auto")
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, legionella=True) for m in range(0, 15)]) == (
        Besluit.GEEN,
        "legionellarun",
    )


def test_een_keer_per_dag():
    b = Zonnebuffer(60, 2500)
    besluit = _reeks(b, [_w(m) for m in range(0, 15)], laatste_dag=date(2027, 5, 1))
    assert besluit == (Besluit.GEEN, "vandaag_al")


def test_onbekend_netvermogen_start_niet():
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, net=None) for m in range(0, 15)])[0] == Besluit.GEEN


def test_stoppen():
    sinds = T0
    b = Zonnebuffer(60, 2500)
    assert b.beoordeel(_w(5, net=500), sinds, None)[0] == Besluit.GEEN
    assert b.beoordeel(_w(5, boiler=59), sinds, None) == (Besluit.STOP, "op_temperatuur")
    assert b.beoordeel(_w(5, auto=True), sinds, None) == (Besluit.STOP, "auto")
    assert b.beoordeel(_w(5, legionella=True), sinds, None) == (Besluit.STOP, "legionellarun")
    assert b.beoordeel(_w(180), sinds, None) == (Besluit.STOP, "max_duur")


def test_stop_na_kwartier_afname():
    b = Zonnebuffer(60, 2500)
    besluit = _reeks(b, [_w(m, net=1500) for m in range(0, 15)], lopend_sinds=T0)
    assert besluit[0] == Besluit.GEEN
    assert b.beoordeel(_w(15, net=1500), T0, None) == (Besluit.STOP, "geen_overschot")


def test_korte_afname_stopt_niet():
    b = Zonnebuffer(60, 2500)
    _reeks(b, [_w(m, net=1500) for m in range(0, 10)], lopend_sinds=T0)
    b.beoordeel(_w(10, net=-200), T0, None)
    assert b.beoordeel(_w(20, net=1500), T0, None)[0] == Besluit.GEEN


def test_auto_voorrang():
    # Zonder Laadplanner of zonder auto: geen voorrang.
    assert not auto_heeft_voorrang(False, None, False, None)
    assert not auto_heeft_voorrang(True, False, False, 5.0)
    # Laadplanner niet beschikbaar of benodigde energie onbekend: bij twijfel wel.
    assert auto_heeft_voorrang(True, None, False, 0.0)
    assert auto_heeft_voorrang(True, True, False, None)
    # Alleen voor het vertrekdoel, niet tot de laadlimiet.
    assert auto_heeft_voorrang(True, True, False, 3.2)
    assert not auto_heeft_voorrang(True, True, False, 0.0)
    assert not auto_heeft_voorrang(True, True, False, 0.04)
    # Een gastauto gaat altijd voor.
    assert auto_heeft_voorrang(True, True, True, 0.0)


def test_zonladen_auto_telt_als_overschot():
    # Auto boven zijn vertrekdoel laadt 2 kW op zon, meter staat op 0: samen
    # met 600 W teruglevering genoeg voor de boiler.
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, net=-600, auto_zon=2000) for m in range(0, 10)])[0] == Besluit.GEEN
    assert b.beoordeel(_w(10, net=-600, auto_zon=2000), None, None)[0] == Besluit.START
    assert b.overschot_nu == 2600


def test_te_weinig_voor_boiler_gaat_naar_auto():
    # 1,8 kW overschot: de auto laadt ermee, de boiler start niet.
    b = Zonnebuffer(60, 2500)
    besluit = _reeks(b, [_w(m, net=0, auto_zon=1800) for m in range(0, 20)])
    assert besluit == (Besluit.GEEN, "auto_laadt")
    # Zonder zonladen van de auto heet het gewoon te weinig overschot.
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, net=-1800) for m in range(0, 20)]) == (Besluit.GEEN, "geen_overschot")


def test_zonladen_telt_niet_als_auto_voorgaat():
    # Heeft de auto nog energie nodig voor zijn vertrekdoel, dan is zijn
    # zonladen geen overschot voor de boiler.
    w = _w(0, net=-600, auto_zon=2000, auto=True)
    assert w.overschot_w == 600
    b = Zonnebuffer(60, 2500)
    assert _reeks(b, [_w(m, net=-600, auto_zon=2000, auto=True) for m in range(0, 15)]) == (
        Besluit.GEEN,
        "auto",
    )


def test_lopende_buffer_stopt_niet_als_auto_meelaadt():
    # Boiler loopt, de auto laadt met de rest: geen afname, dus geen stop.
    b = Zonnebuffer(60, 2500)
    besluit = _reeks(b, [_w(m, net=0, auto_zon=600) for m in range(0, 30)], lopend_sinds=T0)
    assert besluit == (Besluit.GEEN, "")
