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
    UnitOfElectricPotential,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OtodataConfigEntry


def _packet(key: str, *, enabled: bool = True) -> SensorEntityDescription:
    """A diagnostic text or number with no unit."""
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=enabled,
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
    # Telemetry packet (OTOTELE)
    "battery_voltage": SensorEntityDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "device_temperature": SensorEntityDescription(
        key="device_temperature",
        translation_key="device_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "trouble_status": _packet("trouble_status"),
    "acquisition_mode": _packet("acquisition_mode"),
    "sensor_id": _packet("sensor_id"),
    "tank_table": _packet("tank_table"),
    "report_index": _packet("report_index"),
    "value_type": _packet("value_type"),
    "value_raw": _packet("value_raw"),
    "extra_value_type": _packet("extra_value_type"),
    "extra_value_raw": _packet("extra_value_raw"),
    "raw_capacitance_pf": SensorEntityDescription(
        key="raw_capacitance_pf",
        translation_key="raw_capacitance_pf",
        native_unit_of_measurement="pF",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Network status packet (OTOSTAT)
    "network_signal": SensorEntityDescription(
        key="network_signal",
        translation_key="network_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "network_operator": _packet("network_operator"),
    "network_technology": _packet("network_technology"),
    "network_error": _packet("network_error"),
    "registration_status": _packet("registration_status"),
    "network_last_attempt": SensorEntityDescription(
        key="network_last_attempt",
        translation_key="network_last_attempt",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "network_last_success": SensorEntityDescription(
        key="network_last_success",
        translation_key="network_last_success",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Info packet (OTO3281)
    "firmware": _packet("firmware"),
    "hardware": _packet("hardware"),
    "bootloader": _packet("bootloader"),
    "family": _packet("family"),
    "model_id": _packet("model_id"),
    "supported": _packet("supported"),
    "processor_type": _packet("processor_type"),
    "tx_power": SensorEntityDescription(
        key="tx_power",
        translation_key="tx_power",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Found over a Bluetooth connection
    "fetch_status": _packet("fetch_status"),
    "last_fetch": SensorEntityDescription(
        key="last_fetch",
        translation_key="last_fetch",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "last_fetch_reading": SensorEntityDescription(
        key="last_fetch_reading",
        translation_key="last_fetch_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "command_channel": _packet("command_channel"),
    "gatt_manufacturer": _packet("gatt_manufacturer"),
    "gatt_model": _packet("gatt_model"),
    "gatt_serial": _packet("gatt_serial"),
    "gatt_hardware_revision": _packet("gatt_hardware_revision"),
    "gatt_firmware_revision": _packet("gatt_firmware_revision"),
    "gatt_software_revision": _packet("gatt_software_revision"),
    "gatt_device_name": _packet("gatt_device_name"),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OtodataConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Otodata sensors."""
    coordinator = entry.runtime_data.coordinator
    processor = entry.runtime_data.processor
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
