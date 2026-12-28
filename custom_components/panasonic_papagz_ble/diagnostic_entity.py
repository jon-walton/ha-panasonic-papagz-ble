"""Shared Home Assistant behavior for PAPAGZ diagnostic entities."""

from __future__ import annotations

from homeassistant.helpers.entity import EntityCategory

from .entity import PAPAGZCoordinatorEntity


class PAPAGZDiagnosticEntity(PAPAGZCoordinatorEntity):
    """Base confirmed-state diagnostic attached to the air conditioner."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def entity_category(self) -> EntityCategory:
        """Hide diagnostic values from the primary control surface."""

        return self._attr_entity_category
