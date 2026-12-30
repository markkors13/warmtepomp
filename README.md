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
  (12 uur tot een week), het verbruik per dag over 14 dagen, de gemiddelde
  duur van een verwarmingsrun naast de gemiddelde buitentemperatuur per dag
  (10 dagen, zo lang bewaart de recorder de status) en de COP per dag, week
  of maand.
- **Instellingen**: de legionellaplanning (interval, venster, duur en
  runtemperatuur) met de geplande run en waarom die gekozen is; daaronder de
  huidige instellingen van de warmtepomp.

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

## Ruimteregeling

De ruimteregeling bepaalt hoeveel invloed de kamertemperatuur op de
verwarming heeft. Ze zet de kamermodulatie van de thermostaat (rol
`kamermodulatie`, standaard `select.ebusd_ctlv_hc1roomtempswitchon`) in een
van drie standen:

- **Modulerend:** de kamertemperatuur stuurt de aanvoertemperatuur bij.
- **Thermostaat:** de verwarming schakelt uit zodra de kamer op temperatuur
  is.
- **Uit:** de kamertemperatuur heeft geen invloed; alleen de stooklijn telt.

Het omschakelen doet een gewone Home Assistant-automatisering met
"ruimteregeling" in de naam. Daarin staan de regels als choose-takken die de
select omzetten (`select.select_option`), meestal op grond van het
24-uursgemiddelde van de buitentemperatuur (rol `buiten_gem`) en het
verwachte minimum voor de komende 24 uur (`weather.get_forecasts`, een
template met `fc_min`). De integratie geeft de configuratie van die
automatisering door aan het paneel (`warmtepomp/regeling`, ook voor
gebruikers zonder beheerdersrechten). Het paneel leest er de regels zelf uit;
de grenzen staan dus maar op één plek.

De kaart Ruimteregeling op de statuspagina toont:

- de huidige stand, sinds wanneer, en de laatste omschakeling uit het logboek;
- waarom de regeling in deze stand staat, en wat er nodig is om om te
  schakelen; klopt een regel nu al, dan staat er "schakelt om" en wanneer de
  volgende controle is (de minuut uit de `time_pattern`-trigger);
- het 24-uursgemiddelde en het verwachte minimum, met de grenzen uit de
  regels;
- een grafiek van de verwachte buitentemperatuur voor de komende 24 uur, met
  de grens als stippellijn.

Staat de automatisering uit, ontbreekt ze, of zijn de regels niet te lezen,
dan zegt de kaart dat. Van templates begrijpt het paneel alleen een
vergelijking met `fc_min`; andere voorwaarden tellen als niet vervuld.

## Legionellaruns

Er is geen vast weekschema. De integratie telt de kalenderdagen sinds de
boiler voor het laatst heet was: op de runtemperatuur min 1 °C, door een run,
de zonnebuffer of anders. Elke hete periode zet de teller op nul.

- **Venster** (standaard vanaf dag 3): de zonnebuffer gaat naar de
  runtemperatuur in plaats van zijn eigen temperatuur, zodat een zonnige dag
  de run vervangt. Haalt de zonnebuffer de runtemperatuur, dan vervalt de
  geplande run (met een melding).
- **Run** uiterlijk op de laatste dag (standaard dag 7), overdag. De planner
  kiest het blok met de minste netstroom per dag sinds de laatste hete
  periode: verwachte stroom van de run (bij de verwachte buitentemperatuur,
  via een eenvoudige COP) min de verwachte zon (Solcast), gedeeld door het
  aantal dagen. Zo draait de run zo laat mogelijk, tenzij een eerder blok
  veel zonniger of warmer is. Zonder zonvoorspelling: 13:00 op de laatste
  dag. Is er die dag geen daglicht meer, dan de volgende ochtend.
- Het blok wordt elk kwartier opnieuw gekozen en ligt vast vanaf 2 uur voor
  de start. Na **Stoppen** volgt die dag geen nieuwe run.

Interval, venster, duur en runtemperatuur staan in het paneel onder
Instellingen. De weersverwachting komt uit de rol `weer` (standaard
`weather.open_meteo`, verwachting per uur).

Bij de start zet de integratie de gewenste boilertemperatuur op de
runtemperatuur en onthoudt de waarde van daarvoor; bij het einde zet ze die
terug. De toestand staat in de opslag, dus een herstart midden in een run zet de
boiler daarna alsnog terug. Lukt het zetten niet (ebusd weg), dan probeert ze
het elke minuut opnieuw.

Entiteiten:

- `binary_sensor.warmtepomp_legionellarun`: aan tijdens een run.
- `sensor.warmtepomp_volgende_legionellarun`: start van de geplande run, met
  de verwachte stroom, zon en buitentemperatuur als attributen.

Welke telefoon welke melding krijgt, kies je in
[Configuratie](https://github.com/markkors13/configuratie) (vanaf 0.2.0). Zonder die
integratie, of als geen telefoon de melding krijgt, verschijnt hij in Home
Assistant.

## Zonnebuffer

Als er zonnestroom over is, warmt de warmtepomp de boiler extra op. Daardoor
valt de gewone opwarmronde later op de dag of de volgende ochtend vaak weg.
De integratie kijkt elke halve minuut naar de slimme meter (rol
`netvermogen`, negatief = teruglevering).

- **Start:** minstens 2.500 W teruglevering, 10 minuten lang, en de boiler
  zit op of onder de buffertemperatuur min 8 °C (de hysterese van de
  thermostaat; anders start de warmtepomp niet). De gewenste
  boilertemperatuur gaat dan naar de buffertemperatuur (standaard 60 °C), of
  in het legionellavenster naar de runtemperatuur.
- **Vooruitkijken:** met de Solcast-voorspelling schat de integratie of het
  overschot blijft tot de boiler warm is (ongeveer 5 minuten per graad). Zo
  niet, dan de lagere temperatuur, of geen start (reden `zon_stopt`).
- **Stop:** de boiler is op temperatuur, de woning neemt een kwartier lang
  meer dan 1 kW af, of de buffer loopt 3 uur. Daarna terug naar de normale
  temperatuur.
- Hooguit één buffer per dag. Een legionellarun gaat voor en neemt het over;
  na de run gaat de boiler terug naar de normale temperatuur.
- **De auto gaat voor.** Zolang de auto aangesloten is (attribuut
  `auto_aangesloten` van de strategie-sensor van de Laadplanner) en onder
  zijn laaddoel zit, start de buffer niet, en een lopende buffer stopt.
  Bij twijfel (Laadplanner niet beschikbaar, gastauto, laadstand onbekend)
  gaat de auto ook voor. Zonder Laadplanner-rol werkt de buffer zonder deze
  controle.

Aan of uit, de buffertemperatuur en de minimale teruglevering staan in de
opties. `binary_sensor.warmtepomp_zonnebuffer` is aan zolang de buffer loopt;
het attribuut `reden` zegt anders waarom hij wacht.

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
