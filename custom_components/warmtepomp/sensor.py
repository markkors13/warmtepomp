"""Sensor met de eerstvolgende legionellarun."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .beheer import WarmtepompConfigEntry
from .entity import WarmtepompEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WarmtepompConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([VolgendeRunSensor(entry.runtime_data, "volgende_legionellarun")])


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
        if volgende is None:
            return {}
        return {"einde": volgende.einde.isoformat(), "temperatuur": volgende.temperatuur}
