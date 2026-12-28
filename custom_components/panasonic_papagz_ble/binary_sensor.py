"""PAPAGZ confirmed fault diagnostics."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .diagnostic_entity import PAPAGZDiagnosticEntity


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Expose the confirmed fault state for one air conditioner."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZFaultBinarySensor(coordinator)])


class PAPAGZFaultBinarySensor(PAPAGZDiagnosticEntity, BinarySensorEntity):
    """Report the confirmed PAPAGZ active-fault state as a problem."""

    _attr_translation_key = "fault"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "fault")

    @property
    def is_on(self) -> bool | None:
        """Return only confirmed ERROR_STATUS; never infer from another EPC."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.fault_active

    @property
    def device_class(self) -> BinarySensorDeviceClass:
        """Use Home Assistant's problem semantics."""

        return self._attr_device_class
