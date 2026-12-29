"""Fresh connectable PAPAGZ advertisement discovery for recovery actions."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from .probe import is_papagz_name


@dataclass(frozen=True)
class PapagzAdvertisement:
    """One newly observed connectable PAPAGZ transport candidate."""

    address: str
    name: str | None
    device: Any
    connectable: bool = True


async def async_discover_papagz(
    hass: Any,
    *,
    timeout: float = 10.0,
) -> AsyncIterator[PapagzAdvertisement]:
    """Yield PAPAGZ advertisements received during an active Bluetooth scan.

    Registration happens before yielding, so callers receive fresh scanner
    callbacks rather than reusing the stale config-entry address. Home Assistant
    owns the adapters and active proxies; this integration only observes those
    newly delivered advertisements.
    """

    from homeassistant.components.bluetooth import (
        BluetoothScanningMode,
        async_register_callback,
    )

    queue: asyncio.Queue[PapagzAdvertisement] = asyncio.Queue()
    seen: set[str] = set()

    def discovered(service_info: Any, _change: Any) -> None:
        name = getattr(service_info, "name", None) or getattr(
            service_info.device, "name", None
        )
        address = getattr(service_info, "address", None)
        if (
            not address
            or not is_papagz_name(name)
            or not getattr(service_info, "connectable", True)
        ):
            return
        if address in seen:
            return
        seen.add(address)
        queue.put_nowait(
            PapagzAdvertisement(
                address=address,
                name=name,
                device=service_info.device,
                connectable=getattr(service_info, "connectable", True),
            )
        )

    unregister = async_register_callback(
        hass,
        discovered,
        {"connectable": True},
        BluetoothScanningMode.ACTIVE,
    )
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        while True:
            try:
                yield queue.get_nowait()
                continue
            except asyncio.QueueEmpty:
                pass
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            try:
                yield await asyncio.wait_for(queue.get(), timeout=remaining)
            except TimeoutError:
                return
    finally:
        unregister()
