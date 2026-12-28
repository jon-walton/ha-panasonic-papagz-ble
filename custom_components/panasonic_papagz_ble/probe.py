"""Safe PAPAGZ BLE discovery, read-only inspection, and guarded live writes.

The live Bleak dependency is imported lazily so protocol tests remain offline and
hardware-free. Routine use is read-only. A physical write requires a separate
explicit opt-in plus exact confirmations of the DevID and original setpoint; the
client rechecks both on a fresh connection immediately before writing.
"""

import argparse
import asyncio
from dataclasses import dataclass
import json
import shlex
from typing import Any, Callable

from .const import (
    INDICATE_CHARACTERISTIC_UUID,
    PAPAGZ_LOCAL_NAMES,
    READ_CHARACTERISTIC_UUID,
    SERVICE_UUID,
    WRITE_CHARACTERISTIC_UUID,
)
from .protocol import (
    Capabilities,
    ConfirmedState,
    Identity,
    ProtocolError,
    decode_capabilities,
    decode_confirmed_state,
    decode_identity,
    encode_command,
)


_PAPAGZ_NAMES = PAPAGZ_LOCAL_NAMES


class ProbeTimeoutError(TimeoutError):
    """The unit did not provide every required indication in time."""


class ProbeWriteGuardError(RuntimeError):
    """A live physical write lacks or contradicts an explicit human guard."""


@dataclass(frozen=True)
class DiscoveredAirConditioner:
    """A PAPAGZ advertisement and its transport route."""

    address: str
    local_name: str
    rssi: int | None
    device: Any


@dataclass(frozen=True)
class ProbeResult:
    """The confirmed result of one connected GATT inspection."""

    address: str
    local_name: str
    capability_payload: str
    identity: Identity
    capabilities: Capabilities
    state: ConfirmedState


@dataclass(frozen=True)
class LiveWriteAuthorization:
    """Exact, independently supplied confirmations required before a write."""

    allow_live_write: bool
    confirmed_target: str | None
    confirmed_original_temperature: int | float | None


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


async def write_temperature_air_conditioner(
    target: DiscoveredAirConditioner,
    *,
    original: ProbeResult,
    target_temperature: int,
    authorization: LiveWriteAuthorization,
    client_factory: Callable[..., Any] | None = None,
    connect_timeout: float = 15.0,
    indication_timeout: float = 5.0,
    beep: bool = True,
) -> ProbeResult:
    """Perform exactly one temperature write after all human guards pass.

    The caller must have completed a prior read-only probe. This function validates
    its recorded target and temperature before importing or constructing Bleak,
    then reconnects and rechecks the live identity and original setpoint before
    the sole GATT write. No setup or write retry is performed.
    """

    if not authorization.allow_live_write:
        raise ProbeWriteGuardError(
            "live write refused: pass the explicit --allow-live-write opt-in"
        )
    if authorization.confirmed_target != original.identity.dev_id:
        raise ProbeWriteGuardError(
            "live write refused: confirmed target must exactly match the original DevID"
        )
    if authorization.confirmed_original_temperature != original.state.target_temperature:
        raise ProbeWriteGuardError(
            "live write refused: confirmed original temperature must match the read-only setpoint"
        )
    if original.address != target.address:
        raise ProbeWriteGuardError(
            "live write refused: the read-only result and selected transport target disagree"
        )

    frame = encode_command(target_temperature=target_temperature, beep=beep)
    if client_factory is None:
        try:
            from bleak import BleakClient
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("live probing requires the 'probe' optional dependency") from exc
        client_factory = BleakClient

    identity: Identity | None = None
    state: ConfirmedState | None = None
    protocol_error: ProtocolError | None = None
    initial_complete = asyncio.Event()
    confirmation_complete = asyncio.Event()
    awaiting_confirmation = False
    confirmed: ConfirmedState | None = None

    def handle_indication(_sender: Any, data: bytearray) -> None:
        nonlocal identity, state, protocol_error, confirmed
        raw = bytes(data)
        if not raw:
            return
        try:
            if raw[0] == 0xB1:
                identity = decode_identity(raw)
            elif raw[0] == 0xA1:
                if awaiting_confirmation:
                    candidate = decode_confirmed_state(raw)
                    if candidate.power and candidate.target_temperature == target_temperature:
                        confirmed = candidate
                        confirmation_complete.set()
                else:
                    state = decode_confirmed_state(raw)
        except ProtocolError as exc:
            protocol_error = exc
            if awaiting_confirmation:
                confirmation_complete.set()
            else:
                initial_complete.set()
            return
        if not awaiting_confirmation and identity is not None and state is not None:
            initial_complete.set()

    client = client_factory(target.device, timeout=connect_timeout)
    async with client:
        await client.start_notify(INDICATE_CHARACTERISTIC_UUID, handle_indication)
        try:
            raw_capabilities = await client.read_gatt_char(READ_CHARACTERISTIC_UUID)
            capabilities = decode_capabilities(raw_capabilities)
            try:
                await asyncio.wait_for(initial_complete.wait(), timeout=indication_timeout)
            except TimeoutError as exc:
                raise ProbeTimeoutError(
                    f"timed out after {indication_timeout:g} seconds rechecking the live original state"
                ) from exc
            if protocol_error is not None:
                raise protocol_error
            assert identity is not None
            assert state is not None
            if identity.dev_id != original.identity.dev_id:
                raise ProbeWriteGuardError(
                    "live write refused: the live DevID changed after the read-only confirmation"
                )
            if state.target_temperature != original.state.target_temperature:
                raise ProbeWriteGuardError(
                    "live write refused: the live original temperature changed after the read-only confirmation"
                )

            protocol_error = None
            awaiting_confirmation = True
            await client.write_gatt_char(WRITE_CHARACTERISTIC_UUID, frame, response=True)
            try:
                await asyncio.wait_for(
                    confirmation_complete.wait(), timeout=indication_timeout
                )
            except TimeoutError as exc:
                raise ProbeTimeoutError(
                    "the single GATT write completed without matching A1 confirmation; "
                    "do not replay it automatically"
                ) from exc
            if protocol_error is not None:
                raise protocol_error
            assert confirmed is not None
        finally:
            await client.stop_notify(INDICATE_CHARACTERISTIC_UUID)

    return ProbeResult(
        address=target.address,
        local_name=target.local_name,
        capability_payload=bytes(raw_capabilities).decode("ascii").strip(),
        identity=identity,
        capabilities=capabilities,
        state=confirmed,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build a read-only-by-default CLI with separate live-write guards."""

    parser = argparse.ArgumentParser(
        description=(
            "Inspect a nearby PAPAGZ air conditioner. Physical writes are disabled "
            "unless every live-write guard is supplied explicitly."
        )
    )
    parser.add_argument("--address", help="connect only to this discovered transport address")
    parser.add_argument("--scan-timeout", type=float, default=8.0)
    parser.add_argument("--indication-timeout", type=float, default=5.0)
    write = parser.add_argument_group("explicit live physical write")
    write.add_argument(
        "--allow-live-write",
        action="store_true",
        help="dangerous opt-in; a single physical write may otherwise never occur",
    )
    write.add_argument(
        "--write-temperature",
        type=int,
        metavar="C",
        help="whole-degree setpoint for the one reversible write",
    )
    write.add_argument(
        "--confirm-target",
        metavar="DEV_ID",
        help="exact DevID printed by the required read-only inspection",
    )
    write.add_argument(
        "--confirm-original-temperature",
        type=int,
        metavar="C",
        help="exact original whole-degree setpoint printed by the inspection",
    )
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


def _restoration_command(args: argparse.Namespace, original: ProbeResult) -> str:
    """Render the separate human-invoked command that restores the original value."""

    command = [
        "papagz-probe",
        "--address",
        original.address,
        "--allow-live-write",
        "--write-temperature",
        str(int(original.state.target_temperature)),
        "--confirm-target",
        original.identity.dev_id,
        "--confirm-original-temperature",
        str(args.write_temperature),
    ]
    return " ".join(shlex.quote(part) for part in command)


async def _run(args: argparse.Namespace) -> None:
    write_requested = args.write_temperature is not None
    write_options = (
        args.allow_live_write
        or args.confirm_target is not None
        or args.confirm_original_temperature is not None
    )
    if write_options and not write_requested:
        raise ProbeWriteGuardError(
            "live write options require --write-temperature; no write was attempted"
        )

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
    original = await probe_air_conditioner(
        selected,
        indication_timeout=args.indication_timeout,
    )
    _print_result(original)
    if not write_requested:
        return

    restoration_command = _restoration_command(args, original)
    print("\nLive-write checkpoint (record this before continuing):")
    print(json.dumps({
        "target_dev_id": original.identity.dev_id,
        "original_temperature": original.state.target_temperature,
        "requested_temperature": args.write_temperature,
        "restoration_command": restoration_command,
        "stop_rule": (
            "After the single write, inspect the physical display. If it disagrees "
            "with confirmed state, stop for diagnosis and make no further write."
        ),
    }, indent=2))
    result = await write_temperature_air_conditioner(
        selected,
        original=original,
        target_temperature=args.write_temperature,
        authorization=LiveWriteAuthorization(
            allow_live_write=args.allow_live_write,
            confirmed_target=args.confirm_target,
            confirmed_original_temperature=args.confirm_original_temperature,
        ),
        indication_timeout=args.indication_timeout,
    )
    print("\nSingle-write confirmed result:")
    _print_result(result)
    print("STOP FOR HUMAN CHECK: compare the physical display with the confirmed state.")
    print(f"Recorded restoration command: {restoration_command}")


def main() -> None:
    """Run the read-only-by-default probe CLI."""

    parser = build_parser()
    args = parser.parse_args()
    try:
        asyncio.run(_run(args))
    except (OSError, RuntimeError, ProbeTimeoutError, ProtocolError) as exc:
        parser.exit(1, f"probe failed: {exc}\n")


if __name__ == "__main__":  # pragma: no cover
    main()
