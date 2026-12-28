"""Home Assistant climate entity for confirmed PAPAGZ control."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACMode
from homeassistant.const import UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CommandValidationError, PAPAGZCoordinator
from .protocol import CommandIntent, FanMode, HvacMode, PresetMode, VanePosition

_HA_HVAC_MODES = {
    HvacMode.AUTO: HVACMode.AUTO,
    HvacMode.COOL: HVACMode.COOL,
    HvacMode.HEAT: HVACMode.HEAT,
    HvacMode.DRY: HVACMode.DRY,
    HvacMode.FAN_ONLY: HVACMode.FAN_ONLY,
}
_HVAC_MODES_FROM_HA = {value: key for key, value in _HA_HVAC_MODES.items()}


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Create one confirmed-state climate entity for a config entry."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZClimate(coordinator)])


class PAPAGZClimate(CoordinatorEntity[PAPAGZCoordinator], ClimateEntity):
    """Expose and control confirmed PAPAGZ climate and airflow state."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "papagz"
    _attr_supported_features = ClimateEntityFeature(
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [
        HVACMode.OFF,
        HVACMode.AUTO,
        HVACMode.COOL,
        HVACMode.HEAT,
        HVACMode.DRY,
        HVACMode.FAN_ONLY,
    ]
    _attr_min_temp = 16.0
    _attr_max_temp = 30.0

    def __init__(self, coordinator: PAPAGZCoordinator) -> None:
        super().__init__(coordinator)
        identity = coordinator.identity
        if identity is None:
            raise ValueError("PAPAGZ coordinator has no entry identity")
        self._attr_unique_id = identity.dev_id
        self._attr_device_info = {
            "identifiers": {(DOMAIN, identity.dev_id)},
            "manufacturer": "Panasonic",
            "model": identity.model,
            "name": identity.display_name,
        }
        # The first public climate slice intentionally advertises only the
        # hardware-verified whole-degree CS-Y18KT10N behavior.
        self._attr_target_temperature_step = 1.0

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Advertise only controls supplied by the confirmed capability set."""

        features = ClimateEntityFeature(self._attr_supported_features)
        if self.coordinator.data is not None:
            if self.coordinator.data.capabilities.fan_modes:
                features |= ClimateEntityFeature.FAN_MODE
            features |= ClimateEntityFeature.SWING_MODE
            if self.coordinator.data.capabilities.horizontal_vane_modes:
                features |= ClimateEntityFeature.SWING_HORIZONTAL_MODE
            if len(self.coordinator.data.capabilities.preset_modes) > 1:
                features |= ClimateEntityFeature.PRESET_MODE
        return features

    @property
    def unique_id(self) -> str:
        """Return the DevID-backed entity unique ID."""

        return self._attr_unique_id

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the supported confirmed-state modes."""

        return list(self._attr_hvac_modes)

    @property
    def min_temp(self) -> float:
        """Return the verified lower target-temperature bound."""

        return self._attr_min_temp

    @property
    def max_temp(self) -> float:
        """Return the verified upper target-temperature bound."""

        return self._attr_max_temp

    @property
    def target_temperature_step(self) -> float:
        """Return the verified whole-degree step."""

        return self._attr_target_temperature_step

    @property
    def available(self) -> bool:
        """Use the coordinator's three-failure availability policy."""

        return self.coordinator.available

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return the latest confirmed HVAC mode, preserving OFF separately."""

        if self.coordinator.data is None:
            return None
        if not self.coordinator.data.state.power:
            return HVACMode.OFF
        return _HA_HVAC_MODES[self.coordinator.data.state.mode]

    @property
    def fan_mode(self) -> str | None:
        """Return the latest confirmed normalized fan mode."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.fan.value

    @property
    def fan_modes(self) -> list[str]:
        """Return capability-derived public fan choices."""

        if self.coordinator.data is None:
            return []
        return [mode.value for mode in self.coordinator.data.capabilities.fan_modes]

    @property
    def swing_mode(self) -> str | None:
        """Return the latest confirmed vertical vane mode."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.vertical_vane.value

    @property
    def swing_modes(self) -> list[str]:
        """Return capability-derived vertical vane choices."""

        if self.coordinator.data is None:
            return []
        return [
            mode.value
            for mode in self.coordinator.data.capabilities.vertical_vane_modes
        ]

    @property
    def swing_horizontal_mode(self) -> str | None:
        """Return the latest confirmed horizontal vane mode."""

        if self.coordinator.data is None or not self.swing_horizontal_modes:
            return None
        return self.coordinator.data.state.horizontal_vane.value

    @property
    def swing_horizontal_modes(self) -> list[str]:
        """Return capability-derived horizontal vane choices."""

        if self.coordinator.data is None:
            return []
        return [
            mode.value
            for mode in self.coordinator.data.capabilities.horizontal_vane_modes
        ]

    @property
    def preset_mode(self) -> str | None:
        """Return the latest confirmed comfort preset by stable priority."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.preset_mode.value

    @property
    def preset_modes(self) -> list[str]:
        """Return capability-derived public preset choices."""

        if self.coordinator.data is None:
            return []
        return [
            mode.value
            for mode in self.coordinator.data.capabilities.preset_modes_for_mode(
                self.coordinator.data.state.mode
            )
        ]

    @property
    def native_target_temperature(self) -> float | None:
        """Return the latest confirmed whole-degree target."""

        if self.coordinator.data is None:
            return None
        return self.coordinator.data.state.target_temperature

    @property
    def native_current_temperature(self) -> None:
        """PAPAGZ does not report a current room temperature."""

        return None

    async def _async_write(
        self,
        *,
        power: bool | None = None,
        mode: HvacMode | None = None,
        target_temperature: int | float | None = None,
        fan: FanMode | None = None,
        vertical_vane: VanePosition | None = None,
        horizontal_vane: VanePosition | None = None,
        preset: PresetMode | None = None,
    ) -> None:
        """Run one command transaction, surfacing transport failures to HA."""

        try:
            await self.coordinator.async_write_command(
                CommandIntent(
                    power=power,
                    mode=mode,
                    target_temperature=target_temperature,
                    fan=fan,
                    vertical_vane=vertical_vane,
                    horizontal_vane=horizontal_vane,
                    preset=preset,
                )
            )
        except CommandValidationError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except HomeAssistantError:
            raise
        except Exception as exc:
            raise HomeAssistantError(f"PAPAGZ command failed: {exc}") from exc

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Power on the air conditioner and wait for confirmed state."""

        await self._async_write(power=True)

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Power off the air conditioner and wait for confirmed state."""

        await self._async_write(power=False)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set a running mode, or turn the air conditioner off."""

        if hvac_mode == HVACMode.OFF:
            await self._async_write(power=False)
            return
        try:
            mode = _HVAC_MODES_FROM_HA[hvac_mode]
        except KeyError as exc:
            raise ServiceValidationError(
                f"unsupported HVAC mode: {hvac_mode!r}"
            ) from exc
        await self._async_write(mode=mode)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set a supported fan mode while the air conditioner is confirmed on."""

        if fan_mode not in self.fan_modes:
            raise ServiceValidationError(f"unsupported fan mode: {fan_mode!r}")
        if self.coordinator.data is None or not self.coordinator.data.state.power:
            raise ServiceValidationError(
                "fan changes while the air conditioner is confirmed off "
                "are not supported"
            )
        await self._async_write(fan=FanMode(fan_mode))

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Set a supported vertical vane mode without changing confirmed power."""

        if swing_mode not in self.swing_modes:
            raise ServiceValidationError(
                f"unsupported vertical swing mode: {swing_mode!r}"
            )
        await self._async_write(vertical_vane=VanePosition(swing_mode))

    async def async_set_swing_horizontal_mode(
        self, swing_horizontal_mode: str
    ) -> None:
        """Set a supported horizontal vane mode without changing power."""

        if swing_horizontal_mode not in self.swing_horizontal_modes:
            raise ServiceValidationError(
                f"unsupported horizontal swing mode: {swing_horizontal_mode!r}"
            )
        await self._async_write(horizontal_vane=VanePosition(swing_horizontal_mode))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set a capability-backed comfort preset and wait for A1 readback."""

        try:
            preset = PresetMode(preset_mode)
        except ValueError as exc:
            raise ServiceValidationError(
                f"unsupported preset mode: {preset_mode!r}"
            ) from exc
        state = self.coordinator.data.state if self.coordinator.data else None
        if preset == PresetMode.BOOST:
            if (
                state is None
                or not state.power
                or state.mode not in (HvacMode.COOL, HvacMode.HEAT)
            ):
                raise ServiceValidationError(
                    "boost requires the air conditioner to be confirmed active in "
                    "Cool or Heat mode"
                )
            if preset_mode not in self.preset_modes:
                raise ServiceValidationError(
                    f"unsupported preset mode: {preset_mode!r}"
                )
        elif preset_mode not in self.preset_modes:
            raise ServiceValidationError(f"unsupported preset mode: {preset_mode!r}")
        if preset == PresetMode.SLEEP and (
            state is None or state.mode == HvacMode.FAN_ONLY
        ):
            raise ServiceValidationError("sleep is not supported in fan-only operation")
        await self._async_write(preset=preset)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set a whole-degree target, optionally with its HVAC mode."""

        temperature = kwargs.get("temperature")
        requested_mode = kwargs.get("hvac_mode")
        if temperature is None:
            raise ServiceValidationError("a target temperature is required")
        mode: HvacMode | None = None
        if requested_mode is not None:
            if requested_mode == HVACMode.OFF:
                raise ServiceValidationError(
                    "an off mode cannot be combined with a target temperature"
                )
            try:
                mode = _HVAC_MODES_FROM_HA[requested_mode]
            except KeyError as exc:
                raise ServiceValidationError(
                    f"unsupported HVAC mode: {requested_mode!r}"
                ) from exc
        # Fan-only validation happens after coalescing so a preceding pending
        # COOL/HEAT/etc. mode can make this otherwise-valid compound intent safe.
        await self._async_write(mode=mode, target_temperature=temperature)
