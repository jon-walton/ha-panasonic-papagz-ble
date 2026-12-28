"""Capability-gated PAPAGZ feature switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from .const import DOMAIN
from .coordinator import CommandValidationError, PAPAGZCoordinator
from .entity import PAPAGZCoordinatorEntity, add_entities_once_when_ready
from .protocol import CommandIntent, HvacMode


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Add only the feature switches declared by the confirmed capability set."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    def feature_entities() -> list[PAPAGZFeatureSwitch]:
        if coordinator.data is None:
            return []
        entities: list[PAPAGZFeatureSwitch] = []
        capabilities = coordinator.data.capabilities
        if capabilities.supports_nanoe:
            entities.append(PAPAGZNanoeSwitch(coordinator))
        if capabilities.supports_illumination:
            entities.append(PAPAGZIlluminationSwitch(coordinator))
        if capabilities.supports_aux_heat:
            entities.append(PAPAGZAuxHeatSwitch(coordinator))
        return entities

    add_entities_once_when_ready(
        coordinator,
        predicate=lambda: coordinator.data is not None,
        entities=feature_entities,
        async_add_entities=async_add_entities,
    )


class PAPAGZFeatureSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
    """Base confirmed-state feature switch on the existing air conditioner."""

    async def _async_write(self, intent: CommandIntent) -> None:
        """Run one feature command through the shared coordinator path."""

        try:
            await self.coordinator.async_write_command(intent)
        except CommandValidationError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except HomeAssistantError:
            raise
        except Exception as exc:
            raise HomeAssistantError(f"PAPAGZ command failed: {exc}") from exc


class PAPAGZNanoeSwitch(PAPAGZFeatureSwitch):
    """Expose nanoeX as active operation, including standalone operation."""

    _attr_translation_key = "nanoex"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "nanoex")

    @property
    def available(self) -> bool:
        """Require a state where nanoeX can be controlled without ambiguity."""

        if not super().available or self.coordinator.data is None:
            return False
        state = self.coordinator.data.state
        return not (
            state.power
            and state.mode == HvacMode.FAN_ONLY
            and not state.alone_nanoe
        )

    @property
    def is_on(self) -> bool | None:
        """Return active nanoeX operation, not an inactive firmware latch."""

        if self.coordinator.data is None:
            return None
        state = self.coordinator.data.state
        if state.nanoe is None:
            return None
        return state.power and state.nanoe

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Start normal or standalone nanoeX operation by confirmed state."""

        if not self.available:
            raise ServiceValidationError(
                "nanoeX activation is not supported in ordinary fan-only operation"
            )
        await self._async_write(CommandIntent(nanoe=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Stop normal or standalone nanoeX operation by confirmed state."""

        if not self.available:
            raise ServiceValidationError(
                "nanoeX control is not supported in ordinary fan-only operation"
            )
        await self._async_write(CommandIntent(nanoe=False))


class PAPAGZIlluminationSwitch(PAPAGZFeatureSwitch):
    """Expose confirmed panel-illumination state."""

    _attr_translation_key = "illumination"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "illumination")

    @property
    def is_on(self) -> bool | None:
        """Return confirmation-only panel-illumination state."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.illumination

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Enable panel illumination and wait for matching A1 state."""

        await self._async_write(CommandIntent(illumination=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable panel illumination and wait for matching A1 state."""

        await self._async_write(CommandIntent(illumination=False))


class PAPAGZAuxHeatSwitch(PAPAGZFeatureSwitch):
    """Expose Auxiliary Heat only while confirmed state is in Heat mode."""

    _attr_translation_key = "aux_heat"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "aux_heat")

    @property
    def available(self) -> bool:
        """Require coordinator availability and confirmed Heat mode."""

        if not super().available or self.coordinator.data is None:
            return False
        state = self.coordinator.data.state
        return state.power and state.mode == HvacMode.HEAT

    @property
    def is_on(self) -> bool | None:
        """Return confirmation-only Auxiliary Heat state."""

        if self.coordinator.data is None:
            return None
        state = self.coordinator.data.state
        if not state.power or state.mode != HvacMode.HEAT:
            return False
        return state.aux_heat

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Enable Auxiliary Heat in confirmed Heat mode."""

        if not self.available:
            raise ServiceValidationError(
                "Auxiliary Heat is only available in confirmed Heat mode"
            )
        await self._async_write(CommandIntent(aux_heat=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable Auxiliary Heat in confirmed Heat mode."""

        if not self.available:
            raise ServiceValidationError(
                "Auxiliary Heat is only available in confirmed Heat mode"
            )
        await self._async_write(CommandIntent(aux_heat=False))
