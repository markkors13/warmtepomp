"""Constanten voor de Warmtepomp-integratie.

Importeert bewust niets uit Home Assistant, zodat pure modules het ook
kunnen gebruiken.
"""

from __future__ import annotations

DOMAIN = "warmtepomp"

# Rollen van de gekoppelde entiteiten (sleutels in entry.data).
CONF_BOILER_DOEL = "boiler_doel"
CONF_BOILER = "boiler"
CONF_STATUS = "status"
CONF_BINNEN = "binnen"
CONF_BINNEN_WENS = "binnen_wens"
CONF_BUITEN = "buiten"
CONF_BUITEN_GEM = "buiten_gem"
CONF_AANVOER = "aanvoer"
CONF_AANVOER_WENS = "aanvoer_wens"
CONF_RETOUR = "retour"
CONF_DELTA_T = "delta_t"
CONF_VERMOGEN = "vermogen"
CONF_OPBRENGST = "opbrengst"
CONF_COMPRESSOR = "compressor"
CONF_INTEGRAAL = "integraal"
CONF_INTEGRAAL_START = "integraal_start"
CONF_DRUK = "druk"
CONF_DOORSTROMING = "doorstroming"
CONF_COP_VERWARMING = "cop_verwarming"
CONF_COP_WARM_WATER = "cop_warm_water"
CONF_ENERGIE_VERWARMING = "energie_verwarming"
CONF_ENERGIE_WARM_WATER = "energie_warm_water"
CONF_ENERGIE_KOELEN = "energie_koelen"
CONF_GRAADDAG = "graaddag"
CONF_LUCHTVOCHTIGHEID = "luchtvochtigheid"
# Vervallen sinds minor version 3: het dauwpunt rekent de integratie zelf uit.
CONF_DAUWPUNT = "dauwpunt"
CONF_STOOKLIJN = "stooklijn"
CONF_MIN_AANVOER = "min_aanvoer"
CONF_KAMERMODULATIE = "kamermodulatie"
CONF_STROOMPRIJS = "stroomprijs"
CONF_DRIEWEGKLEP = "driewegklep"
CONF_VENTILATOR_1 = "ventilator_1"
CONF_VENTILATOR_2 = "ventilator_2"
# Zonnebuffer: slimme meter en de Laadplanner (de auto gaat voor tot zijn
# vertrekdoel; daarboven telt zijn zonladen als overschot).
CONF_NETVERMOGEN = "netvermogen"
CONF_LAADPLANNER = "laadplanner"
CONF_AUTO_BENODIGD = "auto_benodigd"
CONF_AUTO_ZON = "auto_zon"
# Vervallen sinds minor version 5: de auto gaat alleen nog voor tot zijn
# vertrekdoel (CONF_AUTO_BENODIGD), niet tot zijn laadlimiet.
CONF_LAADSTAND = "laadstand"
CONF_LAADDOEL = "laaddoel"
# Legionellaplanning: buitentemperatuur per uur voor de keuze van het blok.
CONF_WEER = "weer"

# (rol, domeinen, verplicht). Volgorde = volgorde in het formulier.
ENTITEIT_VELDEN: list[tuple[str, list[str], bool]] = [
    (CONF_BOILER_DOEL, ["number"], True),
    (CONF_BOILER, ["sensor"], True),
    (CONF_STATUS, ["sensor"], False),
    (CONF_BINNEN, ["sensor"], False),
    (CONF_BINNEN_WENS, ["number", "sensor"], False),
    (CONF_BUITEN, ["sensor"], False),
    (CONF_BUITEN_GEM, ["number", "sensor"], False),
    (CONF_AANVOER, ["sensor"], False),
    (CONF_AANVOER_WENS, ["sensor"], False),
    (CONF_RETOUR, ["sensor"], False),
    (CONF_DELTA_T, ["sensor"], False),
    (CONF_VERMOGEN, ["sensor"], False),
    (CONF_OPBRENGST, ["sensor"], False),
    (CONF_COMPRESSOR, ["sensor"], False),
    (CONF_INTEGRAAL, ["sensor"], False),
    (CONF_INTEGRAAL_START, ["number", "sensor"], False),
    (CONF_DRUK, ["sensor"], False),
    (CONF_DOORSTROMING, ["sensor"], False),
    (CONF_COP_VERWARMING, ["sensor"], False),
    (CONF_COP_WARM_WATER, ["sensor"], False),
    (CONF_ENERGIE_VERWARMING, ["sensor"], False),
    (CONF_ENERGIE_WARM_WATER, ["sensor"], False),
    (CONF_ENERGIE_KOELEN, ["sensor"], False),
    (CONF_GRAADDAG, ["sensor"], False),
    (CONF_LUCHTVOCHTIGHEID, ["sensor"], False),
    (CONF_STOOKLIJN, ["sensor", "number"], False),
    (CONF_MIN_AANVOER, ["number", "sensor"], False),
    (CONF_KAMERMODULATIE, ["select", "sensor"], False),
    (CONF_STROOMPRIJS, ["sensor"], False),
    (CONF_DRIEWEGKLEP, ["sensor"], False),
    (CONF_VENTILATOR_1, ["sensor"], False),
    (CONF_VENTILATOR_2, ["sensor"], False),
    (CONF_NETVERMOGEN, ["sensor"], False),
    (CONF_LAADPLANNER, ["sensor"], False),
    (CONF_AUTO_BENODIGD, ["sensor"], False),
    (CONF_AUTO_ZON, ["sensor"], False),
    (CONF_WEER, ["weather"], False),
]

# Standaardwaarden, gecontroleerd in Home Assistant op 2026-12-06.
STANDAARD_ENTITEITEN: dict[str, str] = {
    CONF_BOILER_DOEL: "number.ebusd_ctlv_warmwassertempdesired",
    CONF_BOILER: "sensor.ebusd_ctlv_ebusd_ctlv_warmwasserstoragetemp_tempv",
    CONF_STATUS: "sensor.ebusd_hmu00_ebusd_hmu00_statuscode",
    CONF_BINNEN: "sensor.ebusd_ctlv_ebusd_ctlv_z1roomtemp_tempv",
    CONF_BINNEN_WENS: "number.ebusd_ctlv_z1actualroomtempdesired",
    CONF_BUITEN: "sensor.ebusd_broadcast_ebusd_broadcast_outsidetemp_temp2",
    CONF_BUITEN_GEM: "number.ebusd_ctlv_outsidetempavg",
    CONF_AANVOER: "sensor.ebusd_hmu00_ebusd_hmu00_flowtemp",
    CONF_AANVOER_WENS: "sensor.ebusd_ctlv_ebusd_ctlv_hc1actualflowtempdesired_tempv",
    CONF_RETOUR: "sensor.ebusd_hmu00_ebusd_hmu00_returntemp_temps2",
    CONF_DELTA_T: "sensor.delta_t",
    CONF_VERMOGEN: "sensor.ebusd_hmu00_rundataelectricpowerconsumption",
    CONF_OPBRENGST: "sensor.ebusd_hmu00_ebusd_hmu00_currentyieldpower",
    CONF_COMPRESSOR: "sensor.ebusd_hmu00_ebusd_hmu00_compressorspeedsensor",
    CONF_INTEGRAAL: "sensor.ebusd_hmu00_ebusd_hmu00_energyintegral_integral",
    CONF_INTEGRAAL_START: "number.ebusd_hmu00_energyintegralstartheating",
    CONF_DRUK: "sensor.ebusd_ctlv_ebusd_ctlv_waterpressuresensor_pressv",
    CONF_DOORSTROMING: "sensor.ebusd_hmu00_ebusd_hmu00_heatingflowsensor",
    CONF_COP_VERWARMING: "sensor.ebusd_hmu00_ebusd_hmu00_copheatingmonthsensor",
    CONF_COP_WARM_WATER: "sensor.ebusd_hmu00_ebusd_hmu00_copwarmwatermonthsensor",
    CONF_ENERGIE_VERWARMING: "sensor.warmtepomp_energie_verwarming",
    CONF_ENERGIE_WARM_WATER: "sensor.warmtepomp_energie_warm_water",
    CONF_ENERGIE_KOELEN: "sensor.warmtepomp_energie_koelen",
    CONF_GRAADDAG: "sensor.verwarming_kwh_per_graaddag",
    CONF_LUCHTVOCHTIGHEID: "sensor.ebusd_ctlv_z1roomhumidity",
    CONF_STOOKLIJN: "sensor.ebusd_ctlv_ebusd_ctlv_hc1heatcurve",
    CONF_MIN_AANVOER: "number.ebusd_ctlv_hc1minflowtempdesired",
    CONF_KAMERMODULATIE: "select.ebusd_ctlv_hc1roomtempswitchon",
    CONF_STROOMPRIJS: "sensor.totale_stroomprijs",
    # Installatieschema, toegevoegd op 2026-12-13.
    CONF_DRIEWEGKLEP: "sensor.ebusd_hmu00_ebusd_hmu00_threewayvalvestatus",
    CONF_VENTILATOR_1: "sensor.ebusd_hmu00_ebusd_hmu00_fan1sensor_percent3",
    CONF_VENTILATOR_2: "sensor.ebusd_hmu00_ebusd_hmu00_fan2sensor_percent3",
    # Zonnebuffer, toegevoegd op 2026-12-13.
    CONF_NETVERMOGEN: "sensor.p1_meter_power",
    CONF_LAADPLANNER: "sensor.laadplanner_strategie",
    # Verdeling met de auto, toegevoegd op 2026-12-15.
    CONF_AUTO_BENODIGD: "sensor.laadplanner_benodigde_energie",
    CONF_AUTO_ZON: "sensor.laadplanner_laadvermogen_zon",
    # Legionellaplanning, toegevoegd op 2026-12-22.
    CONF_WEER: "weather.open_meteo",
}

# Zonvoorspelling (Solcast, detailedForecast per halfuur), net als in de
# Laadplanner. Wat bestaat, wordt gelezen.
SOLCAST_ENTITEITEN = [
    "sensor.solcast_pv_forecast_forecast_today",
    "sensor.solcast_pv_forecast_forecast_tomorrow",
    *(f"sensor.solcast_pv_forecast_forecast_day_{dag}" for dag in range(3, 8)),
]

# Versie van de config entry. Per minor version de rollen die erbij kwamen (de
# migratie vult ze met de standaard als die bestaat) en die vervielen.
MINOR_VERSIE = 6
NIEUWE_ROLLEN: dict[int, list[str]] = {
    2: [CONF_DRIEWEGKLEP, CONF_VENTILATOR_1, CONF_VENTILATOR_2],
    4: [CONF_NETVERMOGEN, CONF_LAADPLANNER, CONF_LAADSTAND, CONF_LAADDOEL],
    5: [CONF_AUTO_BENODIGD, CONF_AUTO_ZON],
    6: [CONF_WEER],
}
VERVALLEN_ROLLEN: dict[int, list[str]] = {
    3: [CONF_DAUWPUNT],
    5: [CONF_LAADSTAND, CONF_LAADDOEL],
}

# Opties.
CONF_MELDING_DIENST = "melding_dienst"
# Oude optie (één telefoon); nu per telefoon in het paneel. MELDING_UIT = geen push.
MELDING_UIT = "uit"

# Soorten pushmeldingen: id -> (naam, uitleg).
MELDING_SOORTEN = {
    "gestart": ("Run gestart", "De boiler gaat omhoog voor een legionellarun."),
    "klaar": ("Run klaar of gestopt", "De run is voorbij en de boiler staat weer op de normale temperatuur."),
    "mislukt": ("Doel niet gehaald", "De boiler haalde de temperatuur van de run niet."),
    "overbodig": ("Run niet nodig", "De zonnebuffer haalde de runtemperatuur; de geplande run vervalt."),
}
CONF_NORMALE_TEMPERATUUR = "normale_temperatuur"
STANDAARD_NORMALE_TEMPERATUUR = 50
# Zonnebuffer: boiler extra warm op zonnestroom die over is.
CONF_ZONNEBUFFER = "zonnebuffer"
CONF_BUFFER_TEMPERATUUR = "buffer_temperatuur"
CONF_BUFFER_OVERSCHOT = "buffer_overschot"

# Opslag.
OPSLAG_SLEUTEL = DOMAIN
OPSLAG_VERSIE = 1

# Paneel.
PANEEL_URL = "warmtepomp"
PANEEL_COMPONENT = "warmtepomp-panel"
PANEEL_STATISCH = "/warmtepomp_static"

# Signaal voor entiteiten als de legionella-toestand verandert.
SIGNAAL_BIJGEWERKT = f"{DOMAIN}_bijgewerkt"
# Signaal voor de warmte- en stroomtellers (eens per halve minuut).
SIGNAAL_WARMTE = f"{DOMAIN}_warmte"

# Automatisering die de kamermodulatie omzet; het paneel toont haar regels.
REGELING_NAAM = "ruimteregeling"
