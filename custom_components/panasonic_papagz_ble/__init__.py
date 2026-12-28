"""Panasonic PAPAGZ BLE integration."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_ADDRESS,
    CONF_BEEP_ON_COMMAND,
    CONF_PROTOCOL_DIAGNOSTICS,
    CONFIG_ENTRY_VERSION,
    DEFAULT_BEEP_ON_COMMAND,
    DEFAULT_PROTOCOL_DIAGNOSTICS,
    DOMAIN,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Expose the entry immediately, then read confirmed state in the background."""

    from homeassistant.const import Platform

    from .coordinator import PAPAGZCoordinator

    coordinator = PAPAGZCoordinator(
        hass,
        entry.data[CONF_ADDRESS],
        beep_on_command=lambda: entry.options.get(
            CONF_BEEP_ON_COMMAND,
            DEFAULT_BEEP_ON_COMMAND,
        ),
        protocol_diagnostics_enabled=lambda: entry.options.get(
            CONF_PROTOCOL_DIAGNOSTICS,
            DEFAULT_PROTOCOL_DIAGNOSTICS,
        ),
        expected_identity=_identity_from_entry(entry),
        config_entry=entry,
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(
        entry,
        (
            Platform.CLIMATE,
            Platform.BUTTON,
            Platform.SWITCH,
            Platform.BINARY_SENSOR,
            Platform.SENSOR,
        ),
    )
    request_refresh = getattr(
        coordinator, "async_request_refresh", coordinator.async_refresh
    )
    refresh = request_refresh()
    create_task = getattr(hass, "async_create_task", None)
    if callable(create_task):
        coordinator.initial_refresh_task = create_task(refresh)
    else:  # Offline public-seam tests use a minimal hass object.
        coordinator.initial_refresh_task = asyncio.create_task(refresh)
    return True


def _identity_from_entry(entry: Any) -> Identity:
    """Build stable display identity from config-entry data already proven by setup."""

    from .const import CONF_CATEGORY, CONF_DEV_ID, CONF_MAC, CONF_MODEL
    from .protocol import Identity

    dev_id = entry.data.get(CONF_DEV_ID) or entry.unique_id
    if not dev_id:
        raise ValueError("PAPAGZ config entry has no DevID")
    model = entry.data.get(CONF_MODEL) or dev_id.partition("_0900_")[2]
    mac = entry.data.get(CONF_MAC) or dev_id.partition("_")[0]
    category = entry.data.get(CONF_CATEGORY) or "0900"
    return Identity(dev_id=dev_id, mac=mac, category=category, model=model)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the climate platform and discard this entry's coordinator."""

    from homeassistant.const import Platform

    unloaded = await hass.config_entries.async_unload_platforms(
        entry,
        (
            Platform.CLIMATE,
            Platform.BUTTON,
            Platform.SWITCH,
            Platform.BINARY_SENSOR,
            Platform.SENSOR,
        ),
    )
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Persist command and protocol-diagnostics defaults for older entries."""

    if entry.version > CONFIG_ENTRY_VERSION:
        return False

    options = dict(entry.options)
    options.setdefault(CONF_BEEP_ON_COMMAND, DEFAULT_BEEP_ON_COMMAND)
    options.setdefault(CONF_PROTOCOL_DIAGNOSTICS, DEFAULT_PROTOCOL_DIAGNOSTICS)
    hass.config_entries.async_update_entry(
        entry,
        options=options,
        version=CONFIG_ENTRY_VERSION,
    )
    return True
