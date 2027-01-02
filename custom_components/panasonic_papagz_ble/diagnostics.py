"""Opt-in Home Assistant diagnostics for PAPAGZ protocol state."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import (
    CONF_PROTOCOL_DIAGNOSTICS,
    DEFAULT_PROTOCOL_DIAGNOSTICS,
    DOMAIN,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .client import AirConditionerSnapshot
    from .coordinator import PAPAGZCoordinator


def _hex_properties(properties: dict[int, bytes]) -> dict[str, str]:
    return {
        f"{epc:04X}": value.hex().upper()
        for epc, value in sorted(properties.items())
    }


def _capabilities_snapshot(snapshot: AirConditionerSnapshot) -> dict[str, Any]:
    capabilities = snapshot.capabilities
    return {
        "payload": snapshot.capability_payload,
        "values": list(capabilities.values),
        "temperature_step": capabilities.temperature_step,
        "long_fan_scale": capabilities.long_fan_scale,
        "has_vertical_vane_positions": capabilities.has_vertical_vane_positions,
        "has_horizontal_vane_positions": capabilities.has_horizontal_vane_positions,
        "supports_fresh_air": capabilities.supports_fresh_air,
        "supports_nanoe": capabilities.supports_nanoe,
        "supports_moist_cool": capabilities.supports_moist_cool,
        "supports_strong_cool": capabilities.supports_strong_cool,
        "supports_strong_heat": capabilities.supports_strong_heat,
        "supports_powerful": capabilities.supports_powerful,
        "supports_sleep": capabilities.supports_sleep,
        "supports_self_clean": capabilities.supports_self_clean,
        "supports_internal_drying": capabilities.supports_internal_drying,
        "supports_illumination": capabilities.supports_illumination,
        "supports_sterilization": capabilities.supports_sterilization,
        "supports_aux_heat": capabilities.supports_aux_heat,
        "supports_relative_timer": capabilities.supports_relative_timer,
    }


def _confirmed_state_snapshot(snapshot: AirConditionerSnapshot) -> dict[str, Any]:
    state = snapshot.state
    return {
        "power": state.power,
        "mode": str(state.mode),
        "target_temperature": state.target_temperature,
        "fan": str(state.fan),
        "vertical_vane": str(state.vertical_vane),
        "horizontal_vane": str(state.horizontal_vane),
        "preset_mode": str(state.preset_mode),
        "boost": state.boost,
        "sleep": state.sleep,
        "moist_cool": state.moist_cool,
        "nanoe": state.nanoe,
        "alone_nanoe": state.alone_nanoe,
        "illumination": state.illumination,
        "aux_heat": state.aux_heat,
        "self_clean": state.self_clean,
        "timer_on_enabled": state.timer_on_enabled,
        "timer_on_minutes": state.timer_on_minutes,
        "timer_off_enabled": state.timer_off_enabled,
        "timer_off_minutes": state.timer_off_minutes,
        "fault_active": state.fault_active,
        "error_code": state.error_code,
        "run_forbidden": state.run_forbidden,
        "humidity": state.humidity,
    }


def protocol_diagnostics_payload(
    coordinator: PAPAGZCoordinator,
) -> dict[str, Any]:
    """Build a JSON-safe opt-in snapshot without route or identity fields."""

    snapshot = coordinator.latest_confirmed_snapshot or coordinator.data
    confirmation = coordinator.last_command_confirmation
    payload: dict[str, Any] = {
        "enabled": True,
        "warning": (
            "Raw protocol values are device-identifying data; redact this section "
            "before sharing a diagnostics download."
        ),
        "latest_capabilities": None,
        "parsed_confirmed_state": None,
        "known_epcs": {},
        "unknown_epcs": {},
        "command_confirmation": (
            confirmation.as_diagnostics() if confirmation is not None else None
        ),
    }
    if snapshot is None:
        return payload

    unknown_epcs = snapshot.state.unknown_properties
    payload.update(
        {
            "latest_capabilities": _capabilities_snapshot(snapshot),
            "parsed_confirmed_state": _confirmed_state_snapshot(snapshot),
            "known_epcs": _hex_properties(
                {
                    epc: value
                    for epc, value in snapshot.state.properties.items()
                    if epc not in unknown_epcs
                }
            ),
            "unknown_epcs": _hex_properties(unknown_epcs),
        }
    )
    return payload


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for one entry without reading or writing BLE."""

    if not entry.options.get(
        CONF_PROTOCOL_DIAGNOSTICS,
        DEFAULT_PROTOCOL_DIAGNOSTICS,
    ):
        return {"protocol_diagnostics": {"enabled": False}}

    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return {
            "protocol_diagnostics": {
                "enabled": True,
                "coordinator_available": False,
                "latest_capabilities": None,
                "parsed_confirmed_state": None,
                "known_epcs": {},
                "unknown_epcs": {},
                "command_confirmation": None,
            }
        }
    return {"protocol_diagnostics": protocol_diagnostics_payload(coordinator)}
