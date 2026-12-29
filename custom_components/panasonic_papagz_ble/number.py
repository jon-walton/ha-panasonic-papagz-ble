"""Capability-gated PAPAGZ relative timer duration numbers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTime

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .entity import PAPAGZCoordinatorEntity, add_entities_once_when_ready
from .protocol import CommandIntent


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Add relative timer duration numbers only when declared by capabilities."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]

    def number_entities() -> list[PAPAGZCoordinatorEntity]:
        if coordinator.data is None:
            return []
        if not coordinator.data.capabilities.supports_relative_timer:
            return []
        return [
            PAPAGZTimerOnMinutesNumber(coordinator),
            PAPAGZTimerOffMinutesNumber(coordinator),
        ]

    add_entities_once_when_ready(
        coordinator,
        predicate=lambda: coordinator.data is not None,
        entities=number_entities,
        async_add_entities=async_add_entities,
    )


class _PAPAGZTimerMinutesNumber(PAPAGZCoordinatorEntity, NumberEntity):
    """Shared duration entity behavior for relative PAPAGZ timers."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = 1440
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES


class PAPAGZTimerOnMinutesNumber(_PAPAGZTimerMinutesNumber):
    """Expose relative power-on timer (0xC801) duration in minutes."""

    _attr_translation_key = "timer_on_minutes"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "timer_on_minutes")

    @property
    def native_value(self) -> float | None:
        """Return confirmed power-on timer minutes."""

        if self.coordinator.data is None:
            return None
        minutes = self.coordinator.data.state.timer_on_minutes
        return None if minutes is None else float(minutes)

    async def async_set_native_value(self, value: float) -> None:
        """Write and enable the power-on timer with the requested duration."""

        minutes: int | float = int(value) if float(value).is_integer() else value
        await self._async_write_command(CommandIntent(timer_on_minutes=minutes))


class PAPAGZTimerOffMinutesNumber(_PAPAGZTimerMinutesNumber):
    """Expose relative power-off timer (0xC901) duration in minutes."""

    _attr_translation_key = "timer_off_minutes"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "timer_off_minutes")

    @property
    def native_value(self) -> float | None:
        """Return confirmed power-off timer minutes."""

        if self.coordinator.data is None:
            return None
        minutes = self.coordinator.data.state.timer_off_minutes
        return None if minutes is None else float(minutes)

    async def async_set_native_value(self, value: float) -> None:
        """Write and enable the power-off timer with the requested duration."""

        minutes: int | float = int(value) if float(value).is_integer() else value
        await self._async_write_command(CommandIntent(timer_off_minutes=minutes))
