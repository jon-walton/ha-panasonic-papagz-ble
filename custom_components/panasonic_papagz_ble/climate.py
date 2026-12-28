"""Read-only climate entity for confirmed PAPAGZ state."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACMode
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PAPAGZCoordinator
from .protocol import HvacMode

_HA_HVAC_MODES = {
    HvacMode.AUTO: HVACMode.AUTO,
    HvacMode.COOL: HVACMode.COOL,
    HvacMode.HEAT: HVACMode.HEAT,
    HvacMode.DRY: HVACMode.DRY,
    HvacMode.FAN_ONLY: HVACMode.FAN_ONLY,
}


async def async_setup_entry(hass: Any, entry: Any, async_add_entities: Any) -> None:
    """Create one read-only climate entity for a config entry."""

    coordinator: PAPAGZCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PAPAGZClimate(coordinator)])


class PAPAGZClimate(CoordinatorEntity[PAPAGZCoordinator], ClimateEntity):
    """Expose only confirmed PAPAGZ power, mode, and target temperature."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = ClimateEntityFeature(0)
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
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
        identity = coordinator.data.identity
        self._attr_unique_id = identity.dev_id
        self._attr_device_info = {
            "identifiers": {(DOMAIN, identity.dev_id)},
            "manufacturer": "Panasonic",
            "model": identity.model,
            "name": f"Panasonic {identity.model}",
        }
        # The first public climate slice intentionally advertises only the
        # hardware-verified whole-degree CS-Y18KT10N behavior.
        self._attr_target_temperature_step = 1.0

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Advertise no write controls in the read-only slice."""

        return self._attr_supported_features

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
    def hvac_mode(self) -> HVACMode:
        """Return the latest confirmed HVAC mode, preserving OFF separately."""

        if not self.coordinator.data.state.power:
            return HVACMode.OFF
        return _HA_HVAC_MODES[self.coordinator.data.state.mode]

    @property
    def target_temperature(self) -> float:
        """Return the latest confirmed whole-degree target."""

        return self.coordinator.data.state.target_temperature

    @property
    def current_temperature(self) -> None:
        """PAPAGZ does not report a current room temperature."""

        return None
