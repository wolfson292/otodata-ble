"""Sensors for Otodata tank monitors."""

from __future__ import annotations

from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataProcessor,
    PassiveBluetoothProcessorEntity,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OtodataConfigEntry


def _packet(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.DIAGNOSTIC,
    )


SENSOR_DESCRIPTIONS: dict[str, SensorEntityDescription] = {
    "tank_level": SensorEntityDescription(
        key="tank_level",
        translation_key="tank_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    "tank_level_precise": SensorEntityDescription(
        key="tank_level_precise",
        translation_key="tank_level_precise",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    "cell_signal": SensorEntityDescription(
        key="cell_signal",
        translation_key="cell_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "rssi": SensorEntityDescription(
        key="rssi",
        translation_key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "carrier": SensorEntityDescription(
        key="carrier",
        translation_key="carrier",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "advertised_name": _packet("advertised_name"),
    "binary_data": _packet("binary_data"),
    "info_packet": _packet("info_packet"),
    "telemetry_packet": _packet("telemetry_packet"),
    "status_packet": _packet("status_packet"),
    "other_packet": _packet("other_packet"),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OtodataConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Otodata sensors."""
    coordinator = entry.runtime_data
    processor = PassiveBluetoothDataProcessor(lambda update: update)
    entry.async_on_unload(
        processor.async_add_entities_listener(
            OtodataSensorEntity, async_add_entities
        )
    )
    entry.async_on_unload(
        coordinator.async_register_processor(processor, SensorEntityDescription)
    )


class OtodataSensorEntity(
    PassiveBluetoothProcessorEntity[
        PassiveBluetoothDataProcessor[float | int | str | None, object]
    ],
    SensorEntity,
):
    """An Otodata sensor."""

    @property
    def native_value(self) -> float | int | str | None:
        """Return the value."""
        return self.processor.entity_data.get(self.entity_key)
