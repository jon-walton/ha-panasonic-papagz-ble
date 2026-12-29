"""Manual BLE route-recovery action for PAPAGZ config entries."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .entity import PAPAGZCoordinatorEntity


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Expose one recovery action for the configured air conditioner."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZRescanButton(coordinator)])


class PAPAGZRescanButton(PAPAGZCoordinatorEntity, ButtonEntity):
    """Rescan advertisements, verify DevID and state, and replace the route."""

    _attr_translation_key = "rescan"
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "rescan")

    @property
    def available(self) -> bool:
        """Keep recovery actionable while the air conditioner is unavailable."""

        return True

    async def async_press(self) -> None:
        """Run a fresh active-discovery route recovery transaction."""

        await self._async_call_coordinator(
            self.coordinator.async_rescan(),
            failure_prefix="PAPAGZ route rescan failed",
        )
