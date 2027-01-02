"""Safe PAPAGZ BLE discovery, read-only inspection, and guarded live writes.

The live Bleak dependency is imported lazily so protocol tests remain offline and
hardware-free. Routine use is read-only. A physical write requires a separate
explicit opt-in plus exact confirmations of the DevID and original power/temperature
state; the client rechecks that complete state on a fresh connection before writing.
"""

import argparse
import asyncio
from dataclasses import dataclass, replace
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
    CommandIntent,
    ConfirmedState,
    Identity,
    ProtocolError,
    decode_capabilities,
    encode_command,
)
from .indication import PapagzIndicationCollection, start_indication_subscription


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
    ble_device: Any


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
    confirmed_original: CommandIntent


@dataclass(frozen=True)
class RestorationPlan:
    """Exact, human-invoked commands that restore the pre-test state."""

    commands: tuple[str, ...]
    final_power: bool
    final_temperature: float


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
        ble_device, advertisement = entry
        local_name = advertisement.local_name or ble_device.name or ""
        if not is_papagz_name(local_name):
            continue
        matches.append(
            DiscoveredAirConditioner(
                address=getattr(ble_device, "address", str(fallback_address)),
                local_name=local_name,
                rssi=getattr(advertisement, "rssi", None),
                ble_device=ble_device,
            )
        )
    return sorted(matches, key=lambda match: match.rssi if match.rssi is not None else -10**9, reverse=True)


async def probe_air_conditioner(
    target: DiscoveredAirConditioner,
    *,
    ble_client_factory: Callable[..., Any] | None = None,
    connect_timeout: float = 15.0,
    indication_timeout: float = 5.0,
) -> ProbeResult:
    """Connect, subscribe, read capabilities, collect B1/A1, then disconnect.

    The function has no GATT write code. A fake client factory is the public seam
    used by automated tests, so the test suite never contacts Bluetooth hardware.
    """

    if ble_client_factory is None:
        try:
            from bleak import BleakClient
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("live probing requires the 'probe' optional dependency") from exc
        ble_client_factory = BleakClient

    collection = PapagzIndicationCollection(require_identity=True)
    client = ble_client_factory(target.ble_device, timeout=connect_timeout)
    async with client:
        await start_indication_subscription(
            client, collection, timeout=connect_timeout
        )
        try:
            raw_capabilities = await client.read_gatt_char(READ_CHARACTERISTIC_UUID)
            capabilities = decode_capabilities(raw_capabilities)
            try:
                await collection.wait(indication_timeout)
            except TimeoutError as exc:
                missing = []
                if collection.identity is None:
                    missing.append("B1 identity")
                if collection.state is None:
                    missing.append("A1 confirmed state")
                raise ProbeTimeoutError(
                    f"timed out after {indication_timeout:g} seconds waiting for {' and '.join(missing)}"
                ) from exc
            if collection.protocol_error is not None:
                raise collection.protocol_error
            assert collection.identity is not None
            assert collection.state is not None
        finally:
            await client.stop_notify(INDICATE_CHARACTERISTIC_UUID)

    capability_payload = bytes(raw_capabilities).decode("ascii").strip()
    return ProbeResult(
        address=target.address,
        local_name=target.local_name,
        capability_payload=capability_payload,
        identity=collection.identity,
        capabilities=capabilities,
        state=replace(
            collection.state,
            target_temperature=capabilities.decode_temperature(
                collection.state.target_temperature
            ),
        ),
    )


async def write_air_conditioner(
    target: DiscoveredAirConditioner,
    *,
    original: ProbeResult,
    target_temperature: int | None = None,
    target_power: bool | None = None,
    authorization: LiveWriteAuthorization,
    ble_client_factory: Callable[..., Any] | None = None,
    connect_timeout: float = 15.0,
    indication_timeout: float = 5.0,
    beep: bool = True,
) -> ProbeResult:
    """Perform exactly one guarded write after every human checkpoint passes.

    The caller must have completed a prior read-only probe. This function validates
    its recorded target and complete original state before importing or constructing
    Bleak, then reconnects and rechecks the live identity and complete state before
    the sole GATT write. No setup or write retry is performed.
    """

    if not authorization.allow_live_write:
        raise ProbeWriteGuardError(
            "live write refused: pass the explicit --allow-live-write opt-in"
        )
    if (
        authorization.confirmed_original.power is None
        or authorization.confirmed_original.target_temperature is None
    ):
        raise ProbeWriteGuardError(
            "live write refused: confirm both the original power and temperature"
        )
    if authorization.confirmed_target != original.identity.dev_id:
        raise ProbeWriteGuardError(
            "live write refused: confirmed target must exactly match the original DevID"
        )
    if not authorization.confirmed_original.matches(original.state):
        raise ProbeWriteGuardError(
            "live write refused: confirmed original state must match the read-only state"
        )
    if original.address != target.address:
        raise ProbeWriteGuardError(
            "live write refused: the read-only result and selected transport target disagree"
        )
    if original.capabilities.temperature_step != 1.0:
        raise ProbeWriteGuardError(
            "live write refused: fractional temperature step is not supported"
        )

    frame = encode_command(
        CommandIntent(
            power=target_power,
            target_temperature=target_temperature,
        ),
        beep=beep,
    )
    if ble_client_factory is None:
        try:
            from bleak import BleakClient
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("live probing requires the 'probe' optional dependency") from exc
        ble_client_factory = BleakClient

    collection = PapagzIndicationCollection(require_identity=True)
    client = ble_client_factory(target.ble_device, timeout=connect_timeout)
    async with client:
        await start_indication_subscription(
            client, collection, timeout=connect_timeout
        )
        try:
            raw_capabilities = await client.read_gatt_char(READ_CHARACTERISTIC_UUID)
            capabilities = decode_capabilities(raw_capabilities)
            try:
                await collection.wait(indication_timeout)
            except TimeoutError as exc:
                raise ProbeTimeoutError(
                    f"timed out after {indication_timeout:g} seconds rechecking the live original state"
                ) from exc
            if collection.protocol_error is not None:
                raise collection.protocol_error
            assert collection.identity is not None
            assert collection.state is not None
            identity = collection.identity
            state = collection.state
            if capabilities.temperature_step != 1.0:
                raise ProbeWriteGuardError(
                    "live write refused: the live capabilities changed to an unsupported fractional temperature step"
                )
            if identity.dev_id != original.identity.dev_id:
                raise ProbeWriteGuardError(
                    "live write refused: the live DevID changed after the read-only confirmation"
                )
            if not CommandIntent(
                power=original.state.power,
                target_temperature=original.state.target_temperature,
            ).matches(state):
                raise ProbeWriteGuardError(
                    "live write refused: the live original state changed after the read-only confirmation"
                )

            collection.expect(
                CommandIntent(
                    power=target_power,
                    target_temperature=target_temperature,
                )
            )
            await client.write_gatt_char(WRITE_CHARACTERISTIC_UUID, frame, response=True)
            try:
                await collection.wait(indication_timeout)
            except TimeoutError as exc:
                raise ProbeTimeoutError(
                    "the single GATT write completed without matching A1 confirmation; "
                    "do not replay it automatically"
                ) from exc
            if collection.protocol_error is not None:
                raise collection.protocol_error
            assert collection.state is not None
        finally:
            await client.stop_notify(INDICATE_CHARACTERISTIC_UUID)

    return ProbeResult(
        address=target.address,
        local_name=target.local_name,
        capability_payload=bytes(raw_capabilities).decode("ascii").strip(),
        identity=identity,
        capabilities=capabilities,
        state=collection.state,
    )


async def write_temperature_air_conditioner(
    target: DiscoveredAirConditioner,
    *,
    original: ProbeResult,
    target_temperature: int,
    authorization: LiveWriteAuthorization,
    ble_client_factory: Callable[..., Any] | None = None,
    connect_timeout: float = 15.0,
    indication_timeout: float = 5.0,
    beep: bool = True,
) -> ProbeResult:
    """Perform one guarded temperature write while preserving compatibility."""

    return await write_air_conditioner(
        target,
        original=original,
        target_temperature=target_temperature,
        authorization=authorization,
        ble_client_factory=ble_client_factory,
        connect_timeout=connect_timeout,
        indication_timeout=indication_timeout,
        beep=beep,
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
        "--write-power",
        choices=("on", "off"),
        help="power state for one guarded write (used by an off restoration step)",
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
    write.add_argument(
        "--confirm-original-power",
        choices=("on", "off"),
        help="exact original power state printed by the inspection",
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
            "supports_strong_cool": result.capabilities.supports_strong_cool,
            "supports_strong_heat": result.capabilities.supports_strong_heat,
            "supports_powerful": result.capabilities.supports_powerful,
            "supports_sleep": result.capabilities.supports_sleep,
            "supports_self_clean": result.capabilities.supports_self_clean,
            "supports_internal_drying": result.capabilities.supports_internal_drying,
            "supports_illumination": result.capabilities.supports_illumination,
            "supports_sterilization": result.capabilities.supports_sterilization,
            "supports_aux_heat": result.capabilities.supports_aux_heat,
            "supports_relative_timer": result.capabilities.supports_relative_timer,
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


def build_restoration_plan(
    original: ProbeResult, tested_temperature: int | float
) -> RestorationPlan:
    """Build exact separately invoked commands for restoring the recorded state."""

    original_temperature = int(original.state.target_temperature)
    restore_temperature = [
        "papagz-probe",
        "--address",
        original.address,
        "--allow-live-write",
        "--write-temperature",
        str(original_temperature),
        "--confirm-target",
        original.identity.dev_id,
        "--confirm-original-temperature",
        str(int(tested_temperature)),
        "--confirm-original-power",
        "on",
    ]
    commands = [" ".join(shlex.quote(part) for part in restore_temperature)]
    if not original.state.power:
        restore_power = [
            "papagz-probe",
            "--address",
            original.address,
            "--allow-live-write",
            "--write-power",
            "off",
            "--confirm-target",
            original.identity.dev_id,
            "--confirm-original-temperature",
            str(original_temperature),
            "--confirm-original-power",
            "on",
        ]
        commands.append(" ".join(shlex.quote(part) for part in restore_power))
    return RestorationPlan(
        commands=tuple(commands),
        final_power=original.state.power,
        final_temperature=original.state.target_temperature,
    )


async def _run(args: argparse.Namespace) -> None:
    write_requested = args.write_temperature is not None or args.write_power is not None
    write_options = (
        args.allow_live_write
        or args.confirm_target is not None
        or args.confirm_original_temperature is not None
        or args.confirm_original_power is not None
    )
    if args.write_temperature is not None and args.write_power is not None:
        raise ProbeWriteGuardError(
            "live write options support one temperature or power write, not both"
        )
    if write_options and not write_requested:
        raise ProbeWriteGuardError(
            "live write options require --write-temperature or --write-power; "
            "no write was attempted"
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
    if original.capabilities.temperature_step != 1.0:
        raise ProbeWriteGuardError(
            "live write refused: fractional temperature step is not supported"
        )

    target_power = None if args.write_power is None else args.write_power == "on"
    restoration_plan = (
        build_restoration_plan(original, args.write_temperature)
        if args.write_temperature is not None
        else None
    )
    print("\nLive-write checkpoint (record this before continuing):")
    print(json.dumps({
        "target_dev_id": original.identity.dev_id,
        "original_power": original.state.power,
        "original_temperature": original.state.target_temperature,
        "requested_power": target_power,
        "requested_temperature": args.write_temperature,
        "restoration_commands": (
            list(restoration_plan.commands) if restoration_plan is not None else []
        ),
        "exact_restoration_behavior": (
            None
            if restoration_plan is None
            else (
                "restore the recorded setpoint; if the unit started off, then run "
                "the second command to restore OFF, in the recorded order"
            )
        ),
        "stop_rule": (
            "After the single write, inspect the physical display. If it disagrees "
            "with confirmed state, stop for diagnosis and make no further write."
        ),
    }, indent=2))
    result = await write_air_conditioner(
        selected,
        original=original,
        target_power=target_power,
        target_temperature=args.write_temperature,
        authorization=LiveWriteAuthorization(
            allow_live_write=args.allow_live_write,
            confirmed_target=args.confirm_target,
            confirmed_original=CommandIntent(
                power=(
                    None
                    if args.confirm_original_power is None
                    else args.confirm_original_power == "on"
                ),
                target_temperature=args.confirm_original_temperature,
            ),
        ),
        indication_timeout=args.indication_timeout,
    )
    print("\nSingle-write confirmed result:")
    _print_result(result)
    print("STOP FOR HUMAN CHECK: compare the physical display with the confirmed state.")
    if restoration_plan is not None:
        print("Recorded restoration commands (run only in this order):")
        for command in restoration_plan.commands:
            print(command)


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
