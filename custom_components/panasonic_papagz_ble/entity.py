"""Shared Home Assistant entity and deferred-setup behavior for PAPAGZ."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CommandValidationError, PAPAGZCoordinator, RescanError
from .protocol import CommandIntent


class PAPAGZCoordinatorEntity(CoordinatorEntity[PAPAGZCoordinator]):
    """Base entity attached to the coordinator's confirmed PAPAGZ device."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: PAPAGZCoordinator, unique_suffix: str | None = None
    ) -> None:
        super().__init__(coordinator)
        identity = coordinator.identity
        if identity is None:
            raise ValueError("PAPAGZ coordinator has no entry identity")
        self._attr_unique_id = (
            identity.dev_id
            if unique_suffix is None
            else f"{identity.dev_id}_{unique_suffix}"
        )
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

    async def _async_call_coordinator(
        self,
        action: Awaitable[Any],
        *,
        failure_prefix: str = "PAPAGZ command failed",
    ) -> None:
        """Run one coordinator action, translating domain errors for HA."""

        try:
            await action
        except CommandValidationError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except RescanError as exc:
            raise HomeAssistantError(str(exc)) from exc
        except HomeAssistantError:
            raise
        except Exception as exc:
            raise HomeAssistantError(f"{failure_prefix}: {exc}") from exc

    async def _async_write_command(self, intent: CommandIntent) -> None:
        """Run one command transaction through the shared coordinator path."""

        await self._async_call_coordinator(
            self.coordinator.async_write_command(intent)
        )


class PAPAGZDiagnosticEntity(PAPAGZCoordinatorEntity):
    """Base confirmed-state diagnostic attached to the air conditioner."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC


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
