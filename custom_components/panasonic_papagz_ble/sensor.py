"""PAPAGZ confirmed fault-code and observed-value diagnostics."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .diagnostic_entity import PAPAGZDiagnosticEntity


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Create useful sensors and observe once for a humidity sensor."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZFaultCodeSensor(coordinator)])

    humidity_added = _has_valid_humidity(coordinator)
    remove_listener = None

    def add_humidity_after_first_observation() -> None:
        nonlocal humidity_added, remove_listener
        if humidity_added or not _has_valid_humidity(coordinator):
            return
        humidity_added = True
        async_add_entities([PAPAGZHumiditySensor(coordinator)])
        if remove_listener is not None:
            remove_listener()

    if humidity_added:
        async_add_entities([PAPAGZHumiditySensor(coordinator)])
    else:
        remove_listener = coordinator.async_add_listener(
            add_humidity_after_first_observation
        )


def _has_valid_humidity(coordinator: PAPAGZCoordinator) -> bool:
    return coordinator.data is not None and coordinator.data.state.humidity is not None


class PAPAGZFaultCodeSensor(PAPAGZDiagnosticEntity, SensorEntity):
    """Expose decoded H/F PAPAGZ fault codes with an explicit clear value."""

    _attr_translation_key = "fault_code"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "fault_code")

    @property
    def native_value(self) -> str | None:
        """Map the confirmed no-fault payload to OK without decoding raw data."""

        if self.coordinator.data is None:
            return None
        error_code = self.coordinator.data.state.error_code
        if error_code is None:
            return None
        return "OK" if error_code == "0000" else error_code


class PAPAGZHumiditySensor(PAPAGZDiagnosticEntity, SensorEntity):
    """Expose humidity only after it has been observed in confirmed state."""

    _attr_translation_key = "humidity"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "humidity")

    @property
    def native_value(self) -> int | None:
        """Return the latest valid confirmed humidity observation, if present."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.humidity

    @property
    def device_class(self) -> SensorDeviceClass:
        return self._attr_device_class

    @property
    def state_class(self) -> SensorStateClass:
        return self._attr_state_class

    @property
    def native_unit_of_measurement(self) -> str:
        return self._attr_native_unit_of_measurement
