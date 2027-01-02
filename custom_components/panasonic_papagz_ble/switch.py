"""Capability-gated PAPAGZ feature switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .entity import PAPAGZCoordinatorEntity, add_entities_once_when_ready
from .protocol import CommandIntent, HvacMode


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Add only the feature switches declared by the confirmed capability set."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]

    def feature_entities() -> list[PAPAGZCoordinatorEntity]:
        if coordinator.data is None:
            return []
        entities: list[PAPAGZCoordinatorEntity] = []
        capabilities = coordinator.data.capabilities
        if capabilities.supports_nanoe:
            entities.append(PAPAGZNanoeSwitch(coordinator))
        if capabilities.supports_illumination:
            entities.append(PAPAGZIlluminationSwitch(coordinator))
        if capabilities.supports_aux_heat:
            entities.append(PAPAGZAuxHeatSwitch(coordinator))
        if capabilities.supports_self_clean:
            entities.append(PAPAGZSelfCleanSwitch(coordinator))
        elif capabilities.supports_internal_drying:
            entities.append(PAPAGZInternalDryingSwitch(coordinator))
        if capabilities.supports_relative_timer:
            entities.append(PAPAGZTimerOnSwitch(coordinator))
            entities.append(PAPAGZTimerOffSwitch(coordinator))
        return entities

    add_entities_once_when_ready(
        coordinator,
        predicate=lambda: coordinator.data is not None,
        entities=feature_entities,
        async_add_entities=async_add_entities,
    )


class PAPAGZNanoeSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
    """Expose nanoeX as active operation, including standalone operation."""

    _attr_translation_key = "nanoex"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "nanoex")

    @property
    def is_on(self) -> bool | None:
        """Return active nanoeX operation, not an inactive firmware latch."""

        if self.coordinator.data is None:
            return None
        state = self.coordinator.data.state
        if not state.power:
            return False
        if state.nanoe is None:
            return None
        return state.nanoe

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Start normal or standalone nanoeX operation by confirmed state."""

        await self._async_write_command(CommandIntent(nanoe=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Stop normal or standalone nanoeX operation by confirmed state."""

        await self._async_write_command(CommandIntent(nanoe=False))


class PAPAGZIlluminationSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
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

        await self._async_write_command(CommandIntent(illumination=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable panel illumination and wait for matching A1 state."""

        await self._async_write_command(CommandIntent(illumination=False))


class PAPAGZAuxHeatSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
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
        """Enable Auxiliary Heat; Heat mode is validated after coalescing."""

        await self._async_write_command(CommandIntent(aux_heat=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable Auxiliary Heat; Heat mode is validated after coalescing."""

        await self._async_write_command(CommandIntent(aux_heat=False))


class PAPAGZSelfCleanSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
    """Expose Internal Self-Clean (0x1201) as a capability-gated switch."""

    _attr_translation_key = "self_clean"

    def __init__(
        self, coordinator: PAPAGZCoordinator, key: str = "self_clean"
    ) -> None:
        super().__init__(coordinator, key)

    @property
    def is_on(self) -> bool | None:
        """Return confirmation-only Internal Self-Clean state."""

        if self.coordinator.data is None:
            return None
        state = self.coordinator.data.state
        if state.self_clean is not None:
            return state.self_clean
        if state.power:
            return False
        return None

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Start Internal Self-Clean and wait for matching A1 state."""

        await self._async_write_command(CommandIntent(self_clean=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Cancel Internal Self-Clean and wait for matching A1 state."""

        await self._async_write_command(CommandIntent(self_clean=False))


class PAPAGZInternalDryingSwitch(PAPAGZSelfCleanSwitch):
    """Expose Internal Drying (0x1201, X2[4]=1) as a capability-gated switch."""

    _attr_translation_key = "internal_drying"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "internal_drying")


class PAPAGZTimerOnSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
    """Expose relative power-on timer (0xC801) enable state."""

    _attr_translation_key = "timer_on"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "timer_on")

    @property
    def is_on(self) -> bool | None:
        """Return confirmation-only power-on timer enable state."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.timer_on_enabled

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Enable the relative power-on timer using its confirmed duration."""

        await self._async_write_command(CommandIntent(timer_on_enabled=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable the relative power-on timer."""

        await self._async_write_command(CommandIntent(timer_on_enabled=False))


class PAPAGZTimerOffSwitch(PAPAGZCoordinatorEntity, SwitchEntity):
    """Expose relative power-off timer (0xC901) enable state."""

    _attr_translation_key = "timer_off"

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator, "timer_off")

    @property
    def is_on(self) -> bool | None:
        """Return confirmation-only power-off timer enable state."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.timer_off_enabled

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Enable the relative power-off timer using its confirmed duration."""

        await self._async_write_command(CommandIntent(timer_off_enabled=True))

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable the relative power-off timer."""

        await self._async_write_command(CommandIntent(timer_off_enabled=False))
