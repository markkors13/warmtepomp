# Warmtepomp

Home Assistant-integratie met een eigen zijbalkpaneel voor de warmtepomp, in
dezelfde stijl als de Laadplanner. Vervangt het Lovelace-dashboard
"Warmtepomp" en de legionella-automatiseringen.

## Paneel

- **Status**: de huidige toestand (verwarmen, warm water, koelen,
  stand-by) met de energie-integraal, en een installatieschema: buitenunit
  (aroTHERM plus 125/6), driewegklep, warmwaterboiler en vloerverwarming, met
  de actuele waarden op hun plek (temperaturen, vermogen, COP, doorstroming,
  druk, luchtvochtigheid). De open kant van de klep en het stromende water
  zijn gekleurd. Op een smal scherm staat het schema rechtop. Daaronder de
  ruimteregeling en de volgende legionellarun.
- **Grafieken**: temperaturen, boiler, aanvoer/retour, vermogen, statusbalk
  (12 uur tot een week), het verbruik per dag over 14 dagen en de COP per
  dag, week of maand.
- **Instellingen**: terugkerende legionellaruns met weekdagen, start- en
  eindtijd en doeltemperatuur; daaronder de huidige instellingen van de
  warmtepomp.

## COP

De integratie berekent de COP zelf, uit de waterkant:

    warmte (W) = doorstroming (l/h) × (aanvoer − retour) × 4,16 ÷ 3,6
    COP        = warmte ÷ opgenomen vermogen

Vaillants "opbrengst" (`currentyieldpower`) is alleen de warmte uit de
buitenlucht. De stroom van de compressor komt ook als warmte in het water,
maar die zit er niet in. Een COP uit opbrengst ÷ vermogen valt daardoor
ongeveer 1 te laag uit. Staat de compressor stil, dan telt de warmte als 0:
een ΔT van een paar tienden graad is dan alleen sensorafwijking. Tijdens
ontdooien is de warmte negatief, en zo telt ze ook mee.

Elke halve minuut telt de integratie warmte en stroom op, apart voor
verwarming en warm water (op basis van de status van de buitenunit). Stand-by
telt als stroom voor verwarming. De COP per periode is Σ warmte ÷ Σ stroom, en
niet het gemiddelde van momentwaarden. De grafiek leest de
langetermijnstatistieken van Home Assistant, dus de reeks blijft jaren
bewaard. Dat is genoeg om seizoenen te vergelijken.

Entiteiten (alleen als vermogen, doorstroming, aanvoer en retour gekoppeld
zijn):

- `sensor.warmtepomp_warmtevermogen`: afgegeven warmte nu (W).
- `sensor.warmtepomp_warmte_verwarming`, `sensor.warmtepomp_warmte_warm_water`:
  afgegeven warmte (kWh, oplopend).
- `sensor.warmtepomp_stroom_verwarming`, `sensor.warmtepomp_stroom_warm_water`:
  opgenomen stroom (kWh, oplopend).

## Dauwpunt

De thermostaat geeft via eBUS wel de luchtvochtigheid, maar geen dauwpunt. De
integratie rekent het zelf uit (Magnusformule) uit de binnentemperatuur en de
luchtvochtigheid: `sensor.warmtepomp_dauwpunt` (°C). De sensor bestaat als
beide rollen gekoppeld zijn.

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
