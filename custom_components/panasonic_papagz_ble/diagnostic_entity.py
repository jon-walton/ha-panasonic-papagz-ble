"""Shared Home Assistant behavior for PAPAGZ diagnostic entities."""

from __future__ import annotations

from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator


class PAPAGZDiagnosticEntity(CoordinatorEntity[PAPAGZCoordinator]):
    """Base confirmed-state diagnostic attached to the air conditioner."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PAPAGZCoordinator, unique_suffix: str) -> None:
        super().__init__(coordinator)
        identity = coordinator.identity
        if identity is None:
            raise ValueError("PAPAGZ coordinator has no entry identity")
        self._attr_unique_id = f"{identity.dev_id}_{unique_suffix}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, identity.dev_id)},
            "manufacturer": "Panasonic",
            "model": identity.model,
            "name": identity.display_name,
        }

    @property
    def available(self) -> bool:
        """Follow the coordinator's three-failure availability policy."""

        return self.coordinator.available

    @property
    def unique_id(self) -> str:
        """Return the DevID-backed stable unique ID."""

        return self._attr_unique_id

    @property
    def device_info(self) -> dict:
        """Attach to the existing air-conditioner device."""

        return self._attr_device_info

    @property
    def entity_category(self) -> EntityCategory:
        """Hide diagnostic values from the primary control surface."""

        return self._attr_entity_category
