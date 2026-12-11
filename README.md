# Warmtepomp

Home Assistant-integratie met een eigen zijbalkpaneel voor de warmtepomp, in
dezelfde stijl als de Laadplanner. Vervangt het Lovelace-dashboard
"Warmtepomp" en de legionella-automatiseringen.

## Paneel

- **Status**: boilermeter met gewenste temperatuur, binnen- en
  buitentemperatuur, de huidige toestand (verwarmen, warm water, koelen,
  stand-by), aanvoer/retour, vermogen, COP en de volgende legionellarun.
- **Grafieken**: temperaturen, boiler, aanvoer/retour, vermogen, statusbalk
  (12 uur tot een week) en het verbruik per dag over 14 dagen.
- **Instellingen**: terugkerende legionellaruns met weekdagen, start- en
  eindtijd en doeltemperatuur; daaronder de huidige instellingen van de
  warmtepomp.

## Legionellaruns

Bij de start zet de integratie de gewenste boilertemperatuur op de
doeltemperatuur en onthoudt de waarde van daarvoor; bij het einde zet ze die
terug. Een eindtijd op of vóór de starttijd loopt door tot de volgende dag.
De toestand staat in de opslag, dus een herstart midden in een run zet de
boiler daarna alsnog terug. Lukt het zetten niet (ebusd weg), dan probeert ze
het elke minuut opnieuw.

Entiteiten:

- `binary_sensor.warmtepomp_legionellarun`: aan tijdens een run.
- `sensor.warmtepomp_volgende_legionellarun`: start van de volgende run.

Meldingen gaan naar de notify-dienst uit de opties (standaard de enige
Companion-app), of anders als melding in Home Assistant.

## Installeren

Kopieer `custom_components/warmtepomp` naar `config/custom_components`,
herstart Home Assistant en voeg de integratie toe via Instellingen →
Apparaten & diensten. De entiteiten zijn vooraf ingevuld.

## Tests

```powershell
python -m pytest -q tests
```

`test_beheer.py` heeft het pakket `homeassistant` nodig (geen draaiende
instantie).

## Licentie

[PolyForm Noncommercial 1.0.0](LICENSE): vrij te gebruiken, aan te passen en te delen voor privé- en ander niet-commercieel gebruik. Commercieel gebruik is niet toegestaan.
