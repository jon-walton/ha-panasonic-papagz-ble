"""Manual BLE route-recovery action for PAPAGZ config entries."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator, RescanError


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Expose one recovery action for the configured air conditioner."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZRescanButton(coordinator)])


class PAPAGZRescanButton(CoordinatorEntity[PAPAGZCoordinator], ButtonEntity):
    """Rescan advertisements, verify DevID and state, and replace the route."""

    _attr_has_entity_name = True
    _attr_translation_key = "rescan"
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator)
        identity = coordinator.identity
        if identity is None:
            raise ValueError("PAPAGZ coordinator has no entry identity")
        self._attr_unique_id = f"{identity.dev_id}_rescan"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, identity.dev_id)},
            "manufacturer": "Panasonic",
            "model": identity.model,
            "name": identity.display_name,
        }

    @property
    def available(self) -> bool:
        """Keep recovery actionable while the air conditioner is unavailable."""

        return True

    async def async_press(self) -> None:
        """Run a fresh active-discovery route recovery transaction."""

        try:
            await self.coordinator.async_rescan()
        except RescanError as exc:
            raise HomeAssistantError(str(exc)) from exc
        except HomeAssistantError:
            raise
        except Exception as exc:
            raise HomeAssistantError(f"PAPAGZ route rescan failed: {exc}") from exc
