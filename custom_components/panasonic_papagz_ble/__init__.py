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
    DEFAULT_COMMAND_SETUP_ATTEMPTS,
    DEFAULT_DISCONNECT_COOLDOWN,
    DEFAULT_PROTOCOL_DIAGNOSTICS,
    DEFAULT_SESSION_LINGER_SECONDS,
    DOMAIN,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Expose the entry immediately, then read confirmed state in the background."""

    from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform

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
        session_linger_seconds=DEFAULT_SESSION_LINGER_SECONDS,
        disconnect_cooldown=DEFAULT_DISCONNECT_COOLDOWN,
        command_setup_attempts=DEFAULT_COMMAND_SETUP_ATTEMPTS,
    )

    load_optional = getattr(coordinator, "async_load_optional_state", None)
    if callable(load_optional):
        await load_optional()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(
            entry,
            (
                Platform.CLIMATE,
                Platform.BUTTON,
                Platform.SWITCH,
                Platform.NUMBER,
                Platform.BINARY_SENSOR,
                Platform.SENSOR,
            ),
        )
    except BaseException:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        raise

    clear_store = getattr(coordinator, "async_clear_optional_state_store", None)
    if callable(clear_store):
        await clear_store()

    bus = getattr(hass, "bus", None)
    async_listen_once = getattr(bus, "async_listen_once", None)
    if callable(async_listen_once):

        async def _async_save_on_stop(_event: Any) -> None:
            clear_stop = getattr(coordinator, "clear_stop_unsubscriber", None)
            if callable(clear_stop):
                clear_stop()
            shutdown = getattr(coordinator, "async_shutdown", None)
            if callable(shutdown):
                await shutdown()

        unsub = async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_save_on_stop)
        register_stop = getattr(coordinator, "register_stop_unsubscriber", None)
        if callable(register_stop):
            register_stop(unsub)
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

    from homeassistant.exceptions import ConfigEntryError

    from .const import CONF_CATEGORY, CONF_DEV_ID, CONF_MAC, CONF_MODEL
    from .protocol import Identity, ProtocolError, parse_dev_id

    data = getattr(entry, "data", None) or {}
    dev_id = data.get(CONF_DEV_ID) or getattr(entry, "unique_id", None)
    if not dev_id:
        raise ConfigEntryError("PAPAGZ config entry has no DevID")
    try:
        parsed = parse_dev_id(dev_id)
    except ProtocolError as exc:
        raise ConfigEntryError(f"PAPAGZ config entry has invalid DevID: {exc}") from exc
    return Identity(
        dev_id=parsed.dev_id,
        mac=data.get(CONF_MAC) or parsed.mac,
        category=data.get(CONF_CATEGORY) or parsed.category,
        model=data.get(CONF_MODEL) or parsed.model,
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the climate platform and discard this entry's coordinator."""

    from homeassistant.const import Platform

    unloaded = await hass.config_entries.async_unload_platforms(
        entry,
        (
            Platform.CLIMATE,
            Platform.BUTTON,
            Platform.SWITCH,
            Platform.NUMBER,
            Platform.BINARY_SENSOR,
            Platform.SENSOR,
        ),
    )
    if unloaded:
        coordinator = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        if coordinator is not None:
            shutdown = getattr(coordinator, "async_shutdown", None)
            if callable(shutdown):
                await shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up persisted restart state when a config entry is deleted."""

    from .coordinator import async_remove_optional_state_store

    await async_remove_optional_state_store(hass, entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Persist command and protocol-diagnostics defaults for older entries."""

    if entry.version > CONFIG_ENTRY_VERSION:
        return False
    if entry.version == CONFIG_ENTRY_VERSION:
        return True

    from .const import CONF_CATEGORY, CONF_DEV_ID, CONF_MAC, CONF_MODEL
    from .protocol import ProtocolError, parse_dev_id

    options = dict(entry.options)
    options.setdefault(CONF_BEEP_ON_COMMAND, DEFAULT_BEEP_ON_COMMAND)
    options.setdefault(CONF_PROTOCOL_DIAGNOSTICS, DEFAULT_PROTOCOL_DIAGNOSTICS)

    update_kwargs: dict[str, Any] = {
        "options": options,
        "version": CONFIG_ENTRY_VERSION,
    }
    raw_data = getattr(entry, "data", None)
    if isinstance(raw_data, dict):
        data = dict(raw_data)
        dev_id = data.get(CONF_DEV_ID) or getattr(entry, "unique_id", None)
        if dev_id:
            try:
                parsed = parse_dev_id(dev_id)
            except ProtocolError:
                parsed = None
            if parsed is not None:
                data.setdefault(CONF_DEV_ID, parsed.dev_id)
                data.setdefault(CONF_MAC, parsed.mac)
                data.setdefault(CONF_CATEGORY, parsed.category)
                data.setdefault(CONF_MODEL, parsed.model)
        if data != raw_data:
            update_kwargs["data"] = data

    hass.config_entries.async_update_entry(entry, **update_kwargs)
    return True
