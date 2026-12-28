"""Safe, read-only PAPAGZ BLE discovery and inspection.

The live Bleak dependency is imported lazily so protocol tests remain offline and
hardware-free. This module intentionally exposes no write operation or write CLI.
"""

import argparse
import asyncio
from dataclasses import dataclass
import json
from typing import Any, Callable

from .protocol import (
    Capabilities,
    ConfirmedState,
    Identity,
    ProtocolError,
    decode_capabilities,
    decode_confirmed_state,
    decode_identity,
)


SERVICE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
INDICATE_CHARACTERISTIC_UUID = "0000b007-0000-1000-8000-00805f9b34fb"
READ_CHARACTERISTIC_UUID = "0000b008-0000-1000-8000-00805f9b34fb"

_PAPAGZ_NAMES = ("PAPAGZ-CZ", "PAPAGZ-CS", "PAPAGZ#")


class ProbeTimeoutError(TimeoutError):
    """The unit did not provide every required indication in time."""


@dataclass(frozen=True)
class DiscoveredAirConditioner:
    """A PAPAGZ advertisement and its transport route."""

    address: str
    local_name: str
    rssi: int | None
    device: Any


@dataclass(frozen=True)
class ProbeResult:
    """The read-only result of one connected GATT inspection."""

    address: str
    local_name: str
    capability_payload: str
    identity: Identity
    capabilities: Capabilities
    state: ConfirmedState


def is_papagz_name(name: str | None) -> bool:
    """Return whether an advertised local name matches a supported PAPAGZ form."""

    if not name:
        return False
    upper = name.upper()
    return any(prefix in upper for prefix in _PAPAGZ_NAMES)


async def discover_papagz(
    scanner: Any | None = None,
    *,
    timeout: float = 8.0,
) -> list[DiscoveredAirConditioner]:
    """Discover supported advertisements without connecting or changing state."""

    if scanner is None:
        try:
            from bleak import BleakScanner
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("live probing requires the 'probe' optional dependency") from exc
        scanner = BleakScanner()

    discoveries = await scanner.discover(timeout=timeout, return_adv=True)
    matches: list[DiscoveredAirConditioner] = []
    for fallback_address, entry in discoveries.items():
        device, advertisement = entry
        local_name = advertisement.local_name or device.name or ""
        if not is_papagz_name(local_name):
            continue
        matches.append(
            DiscoveredAirConditioner(
                address=getattr(device, "address", str(fallback_address)),
                local_name=local_name,
                rssi=getattr(advertisement, "rssi", None),
                device=device,
            )
        )
    return sorted(matches, key=lambda match: match.rssi if match.rssi is not None else -10**9, reverse=True)


async def probe_air_conditioner(
    target: DiscoveredAirConditioner,
    *,
    client_factory: Callable[..., Any] | None = None,
    connect_timeout: float = 15.0,
    indication_timeout: float = 5.0,
) -> ProbeResult:
    """Connect, subscribe, read capabilities, collect B1/A1, then disconnect.

    The function has no GATT write code. A fake client factory is the public seam
    used by automated tests, so the test suite never contacts Bluetooth hardware.
    """

    if client_factory is None:
        try:
            from bleak import BleakClient
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("live probing requires the 'probe' optional dependency") from exc
        client_factory = BleakClient

    identity: Identity | None = None
    state: ConfirmedState | None = None
    protocol_error: ProtocolError | None = None
    complete = asyncio.Event()

    def handle_indication(_sender: Any, data: bytearray) -> None:
        nonlocal identity, state, protocol_error
        raw = bytes(data)
        if not raw:
            return
        try:
            if raw[0] == 0xB1:
                identity = decode_identity(raw)
            elif raw[0] == 0xA1:
                state = decode_confirmed_state(raw)
        except ProtocolError as exc:
            protocol_error = exc
            complete.set()
            return
        if identity is not None and state is not None:
            complete.set()

    client = client_factory(target.device, timeout=connect_timeout)
    async with client:
        await client.start_notify(INDICATE_CHARACTERISTIC_UUID, handle_indication)
        try:
            raw_capabilities = await client.read_gatt_char(READ_CHARACTERISTIC_UUID)
            capabilities = decode_capabilities(raw_capabilities)
            try:
                await asyncio.wait_for(complete.wait(), timeout=indication_timeout)
            except TimeoutError as exc:
                missing = []
                if identity is None:
                    missing.append("B1 identity")
                if state is None:
                    missing.append("A1 confirmed state")
                raise ProbeTimeoutError(
                    f"timed out after {indication_timeout:g} seconds waiting for {' and '.join(missing)}"
                ) from exc
            if protocol_error is not None:
                raise protocol_error
            assert identity is not None
            assert state is not None
        finally:
            await client.stop_notify(INDICATE_CHARACTERISTIC_UUID)

    capability_payload = bytes(raw_capabilities).decode("ascii").strip()
    return ProbeResult(
        address=target.address,
        local_name=target.local_name,
        capability_payload=capability_payload,
        identity=identity,
        capabilities=capabilities,
        state=state,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the intentionally read-only command-line interface."""

    parser = argparse.ArgumentParser(
        description="Read-only discovery and inspection of a nearby PAPAGZ air conditioner."
    )
    parser.add_argument("--address", help="connect only to this discovered transport address")
    parser.add_argument("--scan-timeout", type=float, default=8.0)
    parser.add_argument("--indication-timeout", type=float, default=5.0)
    return parser


def _print_result(result: ProbeResult) -> None:
    print(json.dumps({
        "address": result.address,
        "local_name": result.local_name,
        "identity": {
            "dev_id": result.identity.dev_id,
            "mac": result.identity.mac,
            "category": result.identity.category,
            "model": result.identity.model,
        },
        "capability_payload": result.capability_payload,
        "capabilities": {
            "temperature_step": result.capabilities.temperature_step,
            "long_fan_scale": result.capabilities.long_fan_scale,
            "supports_nanoe": result.capabilities.supports_nanoe,
            "supports_moist_cool": result.capabilities.supports_moist_cool,
            "supports_powerful": result.capabilities.supports_powerful,
            "supports_sleep": result.capabilities.supports_sleep,
            "supports_self_clean": result.capabilities.supports_self_clean,
            "supports_illumination": result.capabilities.supports_illumination,
            "supports_sterilization": result.capabilities.supports_sterilization,
            "supports_aux_heat": result.capabilities.supports_aux_heat,
            "supports_fresh_air": result.capabilities.supports_fresh_air,
        },
        "confirmed_state": {
            "power": result.state.power,
            "mode": result.state.mode,
            "target_temperature": result.state.target_temperature,
            "fan": result.state.fan,
            "vertical_vane": result.state.vertical_vane,
            "horizontal_vane": result.state.horizontal_vane,
            "fault_active": result.state.fault_active,
            "error_code": result.state.error_code,
            "run_forbidden": result.state.run_forbidden,
        },
    }, indent=2))


async def _run(args: argparse.Namespace) -> None:
    matches = await discover_papagz(timeout=args.scan_timeout)
    if not matches:
        raise RuntimeError("no PAPAGZ air conditioner advertisements found")
    if args.address:
        selected = next((match for match in matches if match.address == args.address), None)
        if selected is None:
            raise RuntimeError(f"no discovered PAPAGZ air conditioner has address {args.address!r}")
    else:
        selected = matches[0]
        print(f"Connecting read-only to {selected.local_name} ({selected.address})")
    result = await probe_air_conditioner(
        selected,
        indication_timeout=args.indication_timeout,
    )
    _print_result(result)


def main() -> None:
    """Run the read-only probe CLI."""

    parser = build_parser()
    args = parser.parse_args()
    try:
        asyncio.run(_run(args))
    except (OSError, RuntimeError, ProbeTimeoutError, ProtocolError) as exc:
        parser.exit(1, f"probe failed: {exc}\n")


if __name__ == "__main__":  # pragma: no cover
    main()
