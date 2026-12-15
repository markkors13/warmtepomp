"""Gedrag van LegionellaBeheer met een nagebootste Home Assistant.

Vereist het pakket `homeassistant` (wel geïnstalleerd, maar geen draaiende
instantie): opslag, timers en diensten worden vervangen door simpele nepjes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant")

from custom_components.warmtepomp import beheer as beheer_module  # noqa: E402
from custom_components.warmtepomp.beheer import LegionellaBeheer  # noqa: E402
from custom_components.warmtepomp.const import (  # noqa: E402
    CONF_BOILER,
    CONF_BOILER_DOEL,
    CONF_MELDING_DIENST,
)

AMS = ZoneInfo("Europe/Amsterdam")
DOEL = "number.boiler_doel"
BOILER = "sensor.boiler"


class NepStore:
    def __init__(self, *args, **kwargs):
        self.data = None

    async def async_load(self):
        return self.data

    async def async_save(self, data):
        self.data = data

    def async_delay_save(self, functie, vertraging):
        self.data = functie()


class NepHass:
    def __init__(self):
        self.states = {}
        self.aanroepen = []
        self.taken = []
        self.services = SimpleNamespace(async_call=self._call, async_services_for_domain=lambda d: {})

    async def _call(self, domein, dienst, data, blocking=False):
        self.aanroepen.append((domein, dienst, data))
        if (domein, dienst) == ("number", "set_value"):
            self.zet(data["entity_id"], data["value"])

    def zet(self, entity_id, waarde):
        self.states[entity_id] = SimpleNamespace(state=str(waarde))

    def async_create_task(self, coro, eager_start=False):
        self.taken.append(asyncio.ensure_future(coro))


@pytest.fixture
def omgeving(monkeypatch):
    klok = {"nu": datetime(2026, 12, 6, 12, 0, tzinfo=AMS)}
    timers = []
    monkeypatch.setattr(beheer_module, "Store", NepStore)
    monkeypatch.setattr(beheer_module.dt_util, "now", lambda: klok["nu"])
    monkeypatch.setattr(beheer_module.dt_util, "get_default_time_zone", lambda: AMS)
    monkeypatch.setattr(
        beheer_module, "async_track_point_in_utc_time",
        lambda hass, actie, moment: timers.append(moment) or (lambda: None),
    )
    monkeypatch.setattr(
        beheer_module, "async_track_state_change_event", lambda hass, ids, actie: (lambda: None)
    )
    monkeypatch.setattr(beheer_module, "async_dispatcher_send", lambda *a: None)
    meldingen = []
    monkeypatch.setattr(
        beheer_module.persistent_notification, "async_create",
        lambda hass, tekst, title=None, notification_id=None: meldingen.append(title),
    )
    hass = NepHass()
    hass.zet(DOEL, 50)
    hass.zet(BOILER, 48)
    entry = SimpleNamespace(
        data={CONF_BOILER_DOEL: DOEL, CONF_BOILER: BOILER},
        options={CONF_MELDING_DIENST: "uit"},
        entry_id="abc",
    )
    return SimpleNamespace(hass=hass, entry=entry, klok=klok, timers=timers, meldingen=meldingen)


async def _beheer(o) -> LegionellaBeheer:
    beheer = LegionellaBeheer(o.hass, o.entry)
    await beheer.async_laad()
    return beheer


async def test_standaardrun_en_timer(omgeving):
    beheer = await _beheer(omgeving)
    assert [run.id for run in beheer.runs] == ["zondag"]
    await beheer.async_evalueer()
    assert beheer.lopend is None
    assert omgeving.timers[-1] == datetime(2026, 12, 6, 16, 0, tzinfo=AMS)


async def test_start_en_einde(omgeving):
    o = omgeving
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    assert float(o.hass.states[DOEL].state) == 65
    assert beheer.lopend["vorige"] == 50
    assert o.meldingen == ["Legionellarun gestart"]
    assert o.timers[-1] == datetime(2026, 12, 6, 17, 30, tzinfo=AMS)

    # Boiler warmt op; nogmaals evalueren verandert niets.
    beheer.lopend["hoogste"] = 64.5
    await beheer.async_evalueer()
    assert len([a for a in o.hass.aanroepen if a[1] == "set_value"]) == 1

    o.klok["nu"] = datetime(2026, 12, 6, 17, 30, tzinfo=AMS)
    await beheer.async_evalueer()
    assert float(o.hass.states[DOEL].state) == 50
    assert beheer.lopend is None
    assert beheer.laatste["gehaald"] is True
    assert o.meldingen[-1] == "Legionellarun klaar"
    assert o.timers[-1] == datetime(2026, 12, 13, 16, 0, tzinfo=AMS)


async def test_herstart_midden_in_run_zet_terug(omgeving):
    o = omgeving
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 10, tzinfo=AMS)
    await beheer.async_evalueer()
    opslag = beheer._store.data

    # HA staat uit tot na het einde; daarna opnieuw laden uit de opslag.
    tweede = LegionellaBeheer(o.hass, o.entry)
    tweede._store.data = opslag
    await tweede.async_laad()
    o.klok["nu"] = datetime(2026, 12, 6, 19, 0, tzinfo=AMS)
    await tweede.async_evalueer()
    assert float(o.hass.states[DOEL].state) == 50
    assert tweede.lopend is None


async def test_boiler_stond_al_hoog(omgeving):
    o = omgeving
    o.hass.zet(DOEL, 65)
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    assert beheer.lopend["vorige"] == 50.0  # normale temperatuur


async def test_stoppen_start_niet_opnieuw(omgeving):
    o = omgeving
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 15, tzinfo=AMS)
    await beheer.async_evalueer()
    await beheer.async_stop_lopend()
    assert float(o.hass.states[DOEL].state) == 50
    assert beheer.laatste["gestopt"] is True
    o.klok["nu"] = datetime(2026, 12, 6, 16, 45, tzinfo=AMS)
    await beheer.async_evalueer()
    assert beheer.lopend is None
    o.klok["nu"] = datetime(2026, 12, 6, 17, 30, tzinfo=AMS)
    await beheer.async_evalueer()
    assert beheer.overslaan_tot is None


async def test_onbeschikbaar_probeert_opnieuw(omgeving):
    o = omgeving
    o.hass.states[DOEL] = SimpleNamespace(state="unavailable")
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    assert beheer.lopend is None
    assert o.timers[-1] == datetime(2026, 12, 6, 16, 1, tzinfo=AMS)


async def test_run_uitzetten_tijdens_run(omgeving):
    o = omgeving
    beheer = await _beheer(o)
    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    run = beheer.runs[0]
    from dataclasses import replace

    await beheer.async_bewaar_run(replace(run, actief=False))
    assert beheer.lopend is None
    assert float(o.hass.states[DOEL].state) == 50


async def test_meldingen_per_telefoon_en_soort(omgeving):
    o = omgeving
    o.hass.services.async_services_for_domain = lambda d: {
        "mobile_app_a": None,
        "mobile_app_b": None,
        "notify": None,
    }
    beheer = await _beheer(o)
    assert beheer.meldingen == {}  # oude optie "uit": niemand
    await beheer.async_bewaar_melding("notify.mobile_app_a", True, ["gestart", "klaar", "mislukt"])
    await beheer.async_bewaar_melding("notify.mobile_app_b", True, ["klaar", "onzin"])
    assert beheer.meldingen["notify.mobile_app_b"]["soorten"] == ["klaar"]

    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    await asyncio.gather(*o.hass.taken)
    push = [(a[1], a[2]["title"]) for a in o.hass.aanroepen if a[0] == "notify"]
    assert push == [("mobile_app_a", "Legionellarun gestart")]
    assert o.meldingen == []  # gepusht, dus geen melding in HA

    beheer.lopend["hoogste"] = 65
    o.klok["nu"] = datetime(2026, 12, 6, 17, 30, tzinfo=AMS)
    await beheer.async_evalueer()
    await asyncio.gather(*o.hass.taken)
    push = [(a[1], a[2]["title"]) for a in o.hass.aanroepen if a[0] == "notify"]
    assert sorted(push[1:]) == [
        ("mobile_app_a", "Legionellarun klaar"),
        ("mobile_app_b", "Legionellarun klaar"),
    ]


async def test_eerste_keer_krijgt_enige_telefoon_alles(omgeving):
    o = omgeving
    o.entry.options = {}
    o.hass.config_entries = SimpleNamespace(
        async_entries=lambda domein: [SimpleNamespace(data={"device_name": "Marks iPhone"})]
    )
    beheer = await _beheer(o)
    assert beheer.meldingen == {
        "notify.mobile_app_marks_iphone": {"aan": True, "soorten": ["gestart", "klaar", "mislukt"]}
    }
    # Bewaard, zodat een tweede telefoon later niets verandert.
    assert "meldingen" in beheer._store.data


async def test_eerste_keer_remote_telt_als_telefoon(omgeving):
    # De iOS-app kan zich als "… Remote" registreren; dat is dan de echte.
    o = omgeving
    o.entry.options = {}
    o.hass.config_entries = SimpleNamespace(
        async_entries=lambda domein: [
            SimpleNamespace(data={"device_name": "Mark’s iPhone Remote"}),
        ]
    )
    beheer = await _beheer(o)
    assert list(beheer.meldingen) == ["notify.mobile_app_marks_iphone_remote"]


# -- zonnebuffer ----------------------------------------------------------------

NET = "sensor.net"
STRATEGIE = "sensor.strategie"


BENODIGD = "sensor.benodigd"
AUTO_ZON = "sensor.auto_zon"


def _zon(o, net=-3000, aangesloten=False, benodigd=0.0, auto_zon=0):
    from custom_components.warmtepomp.const import (
        CONF_AUTO_BENODIGD,
        CONF_AUTO_ZON,
        CONF_LAADPLANNER,
        CONF_NETVERMOGEN,
    )

    o.entry.data = {
        **o.entry.data,
        CONF_NETVERMOGEN: NET,
        CONF_LAADPLANNER: STRATEGIE,
        CONF_AUTO_BENODIGD: BENODIGD,
        CONF_AUTO_ZON: AUTO_ZON,
    }
    o.hass.zet(NET, net)
    o.hass.zet(BENODIGD, benodigd)
    o.hass.zet(AUTO_ZON, auto_zon)
    o.hass.states[STRATEGIE] = SimpleNamespace(
        state="zon", attributes={"auto_aangesloten": aangesloten, "gast": False}
    )


async def _minuten(beheer, o, van, tot):
    from datetime import timedelta

    begin = o.klok["nu"]
    for minuut in range(van, tot + 1):
        o.klok["nu"] = begin + timedelta(minutes=minuut - van)
        await beheer.async_zon_evalueer()


async def test_zonnebuffer_start_en_stop(omgeving):
    o = omgeving
    _zon(o)
    o.hass.zet(BOILER, 45)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 10)
    assert beheer.buffer is not None
    assert float(o.hass.states[DOEL].state) == 60
    assert beheer.buffer_dag == "2026-12-06"

    o.hass.zet(BOILER, 59.5)
    await beheer.async_zon_evalueer()
    assert beheer.buffer is None
    assert beheer.buffer_laatste["reden"] == "op_temperatuur"
    assert float(o.hass.states[DOEL].state) == 50

    # Vandaag niet nog eens.
    o.hass.zet(BOILER, 45)
    await _minuten(beheer, o, 0, 15)
    assert beheer.buffer is None
    assert beheer.buffer_reden == "vandaag_al"


async def test_zonnebuffer_auto_gaat_voor(omgeving):
    o = omgeving
    _zon(o, aangesloten=True, benodigd=4.5)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 15)
    assert beheer.buffer is None
    assert beheer.buffer_reden == "auto"


async def test_zonnebuffer_auto_op_vertrekdoel(omgeving):
    # Vertrekdoel gehaald, de auto laadt 2,2 kW op zon en de meter staat op 0:
    # dat is genoeg voor de boiler, dus de boiler gaat voor.
    o = omgeving
    _zon(o, net=-400, aangesloten=True, benodigd=0.0, auto_zon=2200)
    o.hass.zet(BOILER, 45)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 10)
    assert beheer.buffer is not None


async def test_zonnebuffer_te_weinig_gaat_naar_auto(omgeving):
    o = omgeving
    _zon(o, net=0, aangesloten=True, benodigd=0.0, auto_zon=1800)
    o.hass.zet(BOILER, 45)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 15)
    assert beheer.buffer is None
    assert beheer.buffer_reden == "auto_laadt"


async def test_zonnebuffer_zonder_vertrek(omgeving):
    # Geen gepland vertrek: de Laadplanner meldt unknown, de auto gaat niet voor.
    o = omgeving
    _zon(o, aangesloten=True)
    o.hass.zet(BENODIGD, "unknown")
    o.hass.zet(BOILER, 45)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 10)
    assert beheer.buffer is not None


async def test_zonnebuffer_laadplanner_weg(omgeving):
    # Benodigde energie niet beschikbaar: bij twijfel gaat de auto voor.
    o = omgeving
    _zon(o, aangesloten=True)
    o.hass.zet(BENODIGD, "unavailable")
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 15)
    assert beheer.buffer is None
    assert beheer.buffer_reden == "auto"


async def test_zonnebuffer_stopt_als_auto_komt(omgeving):
    o = omgeving
    _zon(o)
    o.hass.zet(BOILER, 45)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 10)
    assert beheer.buffer is not None
    o.hass.states[STRATEGIE].attributes["auto_aangesloten"] = True
    o.hass.zet(BENODIGD, 6.0)
    await beheer.async_zon_evalueer()
    assert beheer.buffer is None
    assert float(o.hass.states[DOEL].state) == 50


async def test_legionella_neemt_buffer_over(omgeving):
    o = omgeving
    _zon(o)
    o.hass.zet(BOILER, 45)
    o.klok["nu"] = datetime(2026, 12, 6, 15, 40, tzinfo=AMS)
    beheer = await _beheer(o)
    await _minuten(beheer, o, 0, 10)
    assert beheer.buffer is not None

    o.klok["nu"] = datetime(2026, 12, 6, 16, 0, tzinfo=AMS)
    await beheer.async_evalueer()
    assert beheer.buffer is None
    assert beheer.lopend["vorige"] == 50
    assert float(o.hass.states[DOEL].state) == 65


async def test_zonnebuffer_uit_zonder_meter(omgeving):
    o = omgeving
    beheer = await _beheer(o)
    assert not beheer.zonnebuffer_aan
    await _minuten(beheer, o, 0, 15)
    assert beheer.buffer is None
