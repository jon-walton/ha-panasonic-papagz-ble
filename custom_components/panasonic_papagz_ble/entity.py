"""Shared Home Assistant entity and deferred-setup behavior for PAPAGZ."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator


class PAPAGZCoordinatorEntity(CoordinatorEntity[PAPAGZCoordinator]):
    """Base entity attached to the coordinator's confirmed PAPAGZ device."""

    _attr_has_entity_name = True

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


def add_entities_once_when_ready(
    coordinator: PAPAGZCoordinator,
    *,
    predicate: Callable[[], bool],
    entities: Callable[[], list[Any]],
    async_add_entities: Callable[[list[Any]], Any],
) -> None:
    """Add a deferred entity batch once, after its public predicate becomes true."""

    added = False
    remove_listener: Callable[[], None] | None = None

    def add_when_ready() -> None:
        nonlocal added, remove_listener
        if added or not predicate():
            return
        added = True
        batch = entities()
        if batch:
            async_add_entities(batch)
        if remove_listener is not None:
            remove_listener()

    add_when_ready()
    if not added:
        remove_listener = coordinator.async_add_listener(add_when_ready)
        register = getattr(coordinator, "register_deferred_listener", None)
        if callable(register):
            remove_listener = register(remove_listener)
