"""Panasonic PAPAGZ BLE integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import (
    CONF_ADDRESS,
    CONF_BEEP_ON_COMMAND,
    CONFIG_ENTRY_VERSION,
    DEFAULT_BEEP_ON_COMMAND,
    DOMAIN,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Read the unit once, then expose a per-entry coordinator and climate entity."""

    from homeassistant.const import Platform
    from homeassistant.exceptions import ConfigEntryNotReady

    from .coordinator import PAPAGZCoordinator

    coordinator = PAPAGZCoordinator(
        hass,
        entry.data[CONF_ADDRESS],
        beep_on_command=lambda: entry.options.get(
            CONF_BEEP_ON_COMMAND,
            DEFAULT_BEEP_ON_COMMAND,
        ),
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as exc:
        raise ConfigEntryNotReady(str(exc)) from exc

    if coordinator.data.capabilities.temperature_step != 1.0:
        raise ConfigEntryNotReady(
            "this air conditioner uses an unsupported fractional temperature step"
        )
    if entry.unique_id and coordinator.data.identity.dev_id != entry.unique_id:
        raise ConfigEntryNotReady(
            "the BLE address resolved to a different PAPAGZ DevID; leaving the entry unavailable"
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, (Platform.CLIMATE,))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the climate platform and discard this entry's coordinator."""

    from homeassistant.const import Platform

    unloaded = await hass.config_entries.async_unload_platforms(entry, (Platform.CLIMATE,))
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Persist a per-entry command-beep preference for older entries."""

    if entry.version > CONFIG_ENTRY_VERSION:
        return False

    options = dict(entry.options)
    options.setdefault(CONF_BEEP_ON_COMMAND, DEFAULT_BEEP_ON_COMMAND)
    hass.config_entries.async_update_entry(
        entry,
        options=options,
        version=CONFIG_ENTRY_VERSION,
    )
    return True
