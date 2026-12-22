"""Sensoren: eerstvolgende legionellarun, warmte en stroom voor de COP, dauwpunt."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfEnergy, UnitOfPower, UnitOfTemperature
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .beheer import WarmtepompConfigEntry
from .const import CONF_BINNEN, CONF_LUCHTVOCHTIGHEID, SIGNAAL_WARMTE
from .dauwpunt import dauwpunt
from .entity import WarmtepompEntity
from .warmteteller import WarmteTeller


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WarmtepompConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    beheer = entry.runtime_data
    entiteiten: list[SensorEntity] = [VolgendeRunSensor(beheer, "volgende_legionellarun")]
    teller: WarmteTeller = beheer.warmte
    if teller.compleet:
        entiteiten.append(WarmtevermogenSensor(beheer, "warmtevermogen"))
        for soort in ("verwarming", "warm_water"):
            entiteiten.append(TellerSensor(beheer, f"warmte_{soort}", "warmte", soort))
            entiteiten.append(TellerSensor(beheer, f"stroom_{soort}", "stroom", soort))
    binnen = entry.data.get(CONF_BINNEN)
    vocht = entry.data.get(CONF_LUCHTVOCHTIGHEID)
    if binnen and vocht:
        entiteiten.append(DauwpuntSensor(beheer, "dauwpunt", binnen, vocht))
    async_add_entities(entiteiten)


class VolgendeRunSensor(WarmtepompEntity, SensorEntity):
    _domein = "sensor"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bacteria-outline"

    @property
    def native_value(self) -> datetime | None:
        volgende = self.beheer.volgende()
        return None if volgende is None else volgende.start

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        volgende = self.beheer.volgende()
        gepland = self.beheer.gepland
        if volgende is None or gepland is None:
            return {}
        return {
            "einde": volgende.einde.isoformat(),
            "temperatuur": volgende.temperatuur,
            "vast": bool(gepland.get("vast")),
            "verwachte_stroom_kwh": gepland.get("stroom_kwh"),
            "verwachte_zon_kwh": gepland.get("zon_kwh"),
            "verwachte_buitentemperatuur": gepland.get("buiten"),
        }


class _WarmteEntity(WarmtepompEntity, SensorEntity):
    """Wordt bijgewerkt door de klok van de warmteteller."""

    _domein = "sensor"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAAL_WARMTE, self._bijgewerkt)
        )


class TellerSensor(_WarmteEntity):
    """kWh sinds het begin. Warmte kan even dalen (ontdooien): state class total."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    def __init__(self, beheer, sleutel: str, grootheid: str, soort: str) -> None:
        super().__init__(beheer, sleutel)
        self._grootheid = grootheid
        self._soort = soort
        self._attr_icon = "mdi:fire" if grootheid == "warmte" else "mdi:flash"

    @property
    def native_value(self) -> float:
        return round(getattr(self.beheer.warmte.tellers, self._grootheid)[self._soort], 4)


class WarmtevermogenSensor(_WarmteEntity):
    """Afgegeven warmte nu: doorstroming × ΔT; 0 als de compressor stilstaat."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:heat-wave"

    @property
    def native_value(self) -> float | None:
        warmte = self.beheer.warmte.meting(dt_util.utcnow()).warmte_w
        return None if warmte is None else round(warmte)


def _getal(hass: HomeAssistant, entity_id: str) -> float | None:
    state = hass.states.get(entity_id)
    try:
        return float(state.state)  # type: ignore[union-attr]
    except (AttributeError, TypeError, ValueError):
        return None


class DauwpuntSensor(WarmtepompEntity, SensorEntity):
    """Dauwpunt in huis, uit de binnentemperatuur en de luchtvochtigheid."""

    _domein = "sensor"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:thermometer-water"

    def __init__(self, beheer, sleutel: str, temperatuur_id: str, vocht_id: str) -> None:
        super().__init__(beheer, sleutel)
        self._bronnen = [temperatuur_id, vocht_id]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_track_state_change_event(self.hass, self._bronnen, self._bron_gewijzigd)
        )

    @callback
    def _bron_gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        temperatuur, vocht = (_getal(self.hass, bron) for bron in self._bronnen)
        waarde = dauwpunt(temperatuur, vocht)
        return None if waarde is None else round(waarde, 2)
