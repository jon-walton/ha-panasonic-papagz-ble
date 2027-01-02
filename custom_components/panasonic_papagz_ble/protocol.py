"""Pure PAPAGZ BLE frame decoding and encoding.

This module deliberately has no Home Assistant or Bluetooth-library imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
import json
import re
from typing import Any


class ProtocolError(ValueError):
    """A deterministic PAPAGZ protocol validation failure."""


class MalformedFrameError(ProtocolError):
    """A frame cannot be decoded because its wire representation is invalid."""


class IncompleteStateError(ProtocolError):
    """A structurally valid A1 fragment omits required confirmed-state fields."""


class HvacMode(StrEnum):
    """Confirmed air-conditioner running mode."""

    AUTO = "auto"
    COOL = "cool"
    HEAT = "heat"
    DRY = "dry"
    FAN_ONLY = "fan_only"


class FanMode(StrEnum):
    """Stable public fan output, normalized from protocol-specific steps."""

    AUTO = "auto"
    QUIET = "quiet"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    TURBO = "turbo"

    # Backward-compatible protocol-era aliases. New code uses the public names.
    VOLUME_1 = LOW
    VOLUME_1_1 = LOW
    VOLUME_2 = MEDIUM
    VOLUME_2_1 = MEDIUM
    VOLUME_3 = HIGH
    VOLUME_4 = TURBO


class PresetMode(StrEnum):
    """Stable public PAPAGZ comfort presets."""

    NONE = "none"
    BOOST = "boost"
    SLEEP = "sleep"
    MOIST_COOL = "moist_cool"


class VanePosition(StrEnum):
    """Confirmed vertical or horizontal vane position."""

    STOP = "stop"
    AUTO = "auto"
    SWING = "swing"
    POS_1 = "pos_1"
    POS_2 = "pos_2"
    POS_3 = "pos_3"
    POS_4 = "pos_4"
    POS_5 = "pos_5"
    CENTER = "center"
    FAR_LEFT = "far_left"
    MID_LEFT = "mid_left"
    MID_RIGHT = "mid_right"
    FAR_RIGHT = "far_right"
    WIDE = "wide"


@dataclass(frozen=True)
class Identity:
    """Stable identity contained in a 0xB1 indication."""

    dev_id: str
    mac: str
    category: str
    model: str

    @property
    def display_name(self) -> str:
        """Return a human-distinguishable name, including the MAC suffix."""

        identifier = self.dev_id.partition("_")[0]
        return f"Panasonic {self.model} ({identifier[-4:]})"


@dataclass(frozen=True)
class CommandIntent:
    """Cohesive desired air-conditioner state for a command or readback."""

    power: bool | None = None
    mode: HvacMode | None = None
    target_temperature: int | float | None = None
    fan: FanMode | None = None
    vertical_vane: VanePosition | None = None
    horizontal_vane: VanePosition | None = None
    preset: PresetMode | None = None
    nanoe: bool | None = None
    alone_nanoe: bool | None = None
    illumination: bool | None = None
    aux_heat: bool | None = None
    self_clean: bool | None = None
    timer_on_enabled: bool | None = None
    timer_on_minutes: int | float | None = None
    timer_off_enabled: bool | None = None
    timer_off_minutes: int | float | None = None

    def merged(
        self,
        other: CommandIntent | None = None,
        *,
        power: bool | None = None,
        mode: HvacMode | None = None,
        target_temperature: int | float | None = None,
        fan: FanMode | None = None,
        vertical_vane: VanePosition | None = None,
        horizontal_vane: VanePosition | None = None,
        preset: PresetMode | None = None,
        nanoe: bool | None = None,
        alone_nanoe: bool | None = None,
        illumination: bool | None = None,
        aux_heat: bool | None = None,
        self_clean: bool | None = None,
        timer_on_enabled: bool | None = None,
        timer_on_minutes: int | float | None = None,
        timer_off_enabled: bool | None = None,
        timer_off_minutes: int | float | None = None,
    ) -> CommandIntent:
        """Apply later intent, allowing off to supersede active fields."""

        if other is not None:
            power = other.power if power is None else power
            mode = other.mode if mode is None else mode
            target_temperature = (
                other.target_temperature
                if target_temperature is None
                else target_temperature
            )
            fan = other.fan if fan is None else fan
            vertical_vane = (
                other.vertical_vane if vertical_vane is None else vertical_vane
            )
            horizontal_vane = (
                other.horizontal_vane
                if horizontal_vane is None
                else horizontal_vane
            )
            preset = other.preset if preset is None else preset
            nanoe = other.nanoe if nanoe is None else nanoe
            alone_nanoe = (
                other.alone_nanoe if alone_nanoe is None else alone_nanoe
            )
            illumination = (
                other.illumination if illumination is None else illumination
            )
            aux_heat = other.aux_heat if aux_heat is None else aux_heat
            self_clean = other.self_clean if self_clean is None else self_clean
            timer_on_enabled = (
                other.timer_on_enabled
                if timer_on_enabled is None
                else timer_on_enabled
            )
            timer_on_minutes = (
                other.timer_on_minutes
                if timer_on_minutes is None
                else timer_on_minutes
            )
            timer_off_enabled = (
                other.timer_off_enabled
                if timer_off_enabled is None
                else timer_off_enabled
            )
            timer_off_minutes = (
                other.timer_off_minutes
                if timer_off_minutes is None
                else timer_off_minutes
            )

        if timer_on_enabled is False and (
            other is not None
            and other.timer_on_enabled is False
            and other.timer_on_minutes is None
        ):
            next_timer_on_enabled: bool | None = False
            next_timer_on_minutes: int | float | None = None
        elif (
            other is not None
            and other.timer_on_minutes is not None
            and other.timer_on_enabled is None
        ):
            next_timer_on_enabled = True
            next_timer_on_minutes = timer_on_minutes
        else:
            next_timer_on_enabled = (
                timer_on_enabled
                if timer_on_enabled is not None
                else self.timer_on_enabled
            )
            next_timer_on_minutes = (
                timer_on_minutes
                if timer_on_minutes is not None
                else self.timer_on_minutes
            )

        if timer_off_enabled is False and (
            other is not None
            and other.timer_off_enabled is False
            and other.timer_off_minutes is None
        ):
            next_timer_off_enabled: bool | None = False
            next_timer_off_minutes: int | float | None = None
        elif (
            other is not None
            and other.timer_off_minutes is not None
            and other.timer_off_enabled is None
        ):
            next_timer_off_enabled = True
            next_timer_off_minutes = timer_off_minutes
        else:
            next_timer_off_enabled = (
                timer_off_enabled
                if timer_off_enabled is not None
                else self.timer_off_enabled
            )
            next_timer_off_minutes = (
                timer_off_minutes
                if timer_off_minutes is not None
                else self.timer_off_minutes
            )

        if power is False:
            return CommandIntent(
                power=False,
                vertical_vane=vertical_vane or self.vertical_vane,
                horizontal_vane=horizontal_vane or self.horizontal_vane,
                preset=(
                    PresetMode.NONE
                    if preset == PresetMode.NONE
                    or self.preset == PresetMode.NONE
                    else None
                ),
                nanoe=nanoe,
                alone_nanoe=alone_nanoe,
                illumination=(
                    illumination if illumination is not None else self.illumination
                ),
                aux_heat=aux_heat,
                self_clean=self_clean,
                timer_on_enabled=next_timer_on_enabled,
                timer_on_minutes=next_timer_on_minutes,
                timer_off_enabled=next_timer_off_enabled,
                timer_off_minutes=next_timer_off_minutes,
            )
        active_fields = (
            mode is not None
            or target_temperature is not None
            or preset in (PresetMode.SLEEP, PresetMode.MOIST_COOL)
        )
        if self_clean is True and not active_fields and power is not True:
            return CommandIntent(
                vertical_vane=vertical_vane or self.vertical_vane,
                horizontal_vane=horizontal_vane or self.horizontal_vane,
                illumination=(
                    illumination if illumination is not None else self.illumination
                ),
                self_clean=True,
                timer_on_enabled=next_timer_on_enabled,
                timer_on_minutes=next_timer_on_minutes,
                timer_off_enabled=next_timer_off_enabled,
                timer_off_minutes=next_timer_off_minutes,
            )
        next_power = (
            True
            if active_fields
            else power
            if power is not None
            else None
            if self.power is False and nanoe is True
            else self.power
        )
        next_self_clean = (
            False
            if (active_fields or next_power is True) and self.self_clean is True
            else self_clean
            if self_clean is not None
            else self.self_clean
        )
        return CommandIntent(
            power=next_power,
            mode=mode if mode is not None else self.mode,
            target_temperature=(
                target_temperature
                if target_temperature is not None
                else self.target_temperature
            ),
            fan=fan if fan is not None else self.fan,
            vertical_vane=(
                vertical_vane
                if vertical_vane is not None
                else self.vertical_vane
            ),
            horizontal_vane=(
                horizontal_vane
                if horizontal_vane is not None
                else self.horizontal_vane
            ),
            preset=preset if preset is not None else self.preset,
            nanoe=nanoe if nanoe is not None else self.nanoe,
            alone_nanoe=(
                alone_nanoe if alone_nanoe is not None else self.alone_nanoe
            ),
            illumination=(
                illumination if illumination is not None else self.illumination
            ),
            aux_heat=aux_heat if aux_heat is not None else self.aux_heat,
            self_clean=next_self_clean,
            timer_on_enabled=next_timer_on_enabled,
            timer_on_minutes=next_timer_on_minutes,
            timer_off_enabled=next_timer_off_enabled,
            timer_off_minutes=next_timer_off_minutes,
        )

    def describe_mismatches(
        self,
        state: ConfirmedState,
        *,
        allow_omitted_epcs: frozenset[int] = frozenset(),
    ) -> list[str]:
        """Return human-readable mismatches between declared intent and state."""

        mismatches: list[str] = []
        if self.power is not None and state.power is not self.power:
            mismatches.append(f"power (expected={self.power}, got={state.power})")
        if self.mode is not None and state.mode != self.mode:
            expected_mode = self.mode.value if hasattr(self.mode, "value") else self.mode
            actual_mode = state.mode.value if hasattr(state.mode, "value") else state.mode
            mismatches.append(f"mode (expected={expected_mode}, got={actual_mode})")
        if (
            self.target_temperature is not None
            and state.target_temperature != float(self.target_temperature)
        ):
            mismatches.append(
                f"target_temperature (expected={float(self.target_temperature)}, "
                f"got={state.target_temperature})"
            )
        if self.fan is not None and state.fan != self.fan:
            mismatches.append(f"fan (expected={self.fan}, got={state.fan})")
        if (
            self.vertical_vane is not None
            and state.vertical_vane != self.vertical_vane
        ):
            mismatches.append(
                f"vertical_vane (expected={self.vertical_vane}, got={state.vertical_vane})"
            )
        if (
            self.horizontal_vane is not None
            and state.horizontal_vane != self.horizontal_vane
        ):
            mismatches.append(
                f"horizontal_vane (expected={self.horizontal_vane}, "
                f"got={state.horizontal_vane})"
            )
        if self.preset is not None and state.preset_mode != self.preset:
            mismatches.append(
                f"preset (expected={self.preset}, got={state.preset_mode})"
            )
        if self.nanoe is not None and state.nanoe != self.nanoe:
            mismatches.append(f"nanoe (expected={self.nanoe}, got={state.nanoe})")
        if self.alone_nanoe is not None and state.alone_nanoe != self.alone_nanoe:
            mismatches.append(
                f"alone_nanoe (expected={self.alone_nanoe}, got={state.alone_nanoe})"
            )
        if (
            self.illumination is not None
            and not (0xC101 not in state.properties and 0xC101 in allow_omitted_epcs)
            and state.illumination != self.illumination
        ):
            mismatches.append(
                f"illumination (expected={self.illumination}, got={state.illumination})"
            )
        if (
            self.aux_heat is not None
            and not (0x6C01 not in state.properties and 0x6C01 in allow_omitted_epcs)
            and state.aux_heat != self.aux_heat
        ):
            mismatches.append(
                f"aux_heat (expected={self.aux_heat}, got={state.aux_heat})"
            )
        if (
            self.self_clean is not None
            and not (0x1201 not in state.properties and 0x1201 in allow_omitted_epcs)
            and state.self_clean != self.self_clean
        ):
            mismatches.append(
                f"self_clean (expected={self.self_clean}, got={state.self_clean})"
            )
        if (
            self.timer_on_enabled is not None
            and not (0xC801 not in state.properties and 0xC801 in allow_omitted_epcs)
            and state.timer_on_enabled != self.timer_on_enabled
        ):
            mismatches.append(
                f"timer_on_enabled (expected={self.timer_on_enabled}, "
                f"got={state.timer_on_enabled})"
            )
        if (
            self.timer_on_minutes is not None
            and not (0xC801 not in state.properties and 0xC801 in allow_omitted_epcs)
            and state.timer_on_minutes != int(self.timer_on_minutes)
        ):
            mismatches.append(
                f"timer_on_minutes (expected={int(self.timer_on_minutes)}, "
                f"got={state.timer_on_minutes})"
            )
        if (
            self.timer_off_enabled is not None
            and not (0xC901 not in state.properties and 0xC901 in allow_omitted_epcs)
            and state.timer_off_enabled != self.timer_off_enabled
        ):
            mismatches.append(
                f"timer_off_enabled (expected={self.timer_off_enabled}, "
                f"got={state.timer_off_enabled})"
            )
        if (
            self.timer_off_minutes is not None
            and not (0xC901 not in state.properties and 0xC901 in allow_omitted_epcs)
            and state.timer_off_minutes != int(self.timer_off_minutes)
        ):
            mismatches.append(
                f"timer_off_minutes (expected={int(self.timer_off_minutes)}, "
                f"got={state.timer_off_minutes})"
            )
        return mismatches

    def matches(
        self,
        state: ConfirmedState,
        *,
        allow_omitted_epcs: frozenset[int] = frozenset(),
    ) -> bool:
        """Return whether confirmed state satisfies every declared field."""

        return not self.describe_mismatches(
            state, allow_omitted_epcs=allow_omitted_epcs
        )


@dataclass(frozen=True)
class PlannedCommand:
    """Validated outgoing command frame paired with its expected readback."""

    frame: bytes
    expected: CommandIntent
    readback_epcs: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Capabilities:
    """Decoded six-integer air-conditioner capability set."""

    values: tuple[int, int, int, int, int, int]
    temperature_step: float
    long_fan_scale: bool
    has_vertical_vane_positions: bool
    has_horizontal_vane_positions: bool
    supports_fresh_air: bool
    supports_nanoe: bool
    supports_moist_cool: bool
    supports_strong_cool: bool
    supports_strong_heat: bool
    supports_sleep: bool
    supports_self_clean: bool
    supports_internal_drying: bool
    supports_illumination: bool
    supports_sterilization: bool
    supports_aux_heat: bool
    supports_relative_timer: bool

    @property
    def fan_modes(self) -> tuple[FanMode, ...]:
        """Return public fan choices supported by the declared scale."""

        if not self.long_fan_scale:
            # The capability bit identifies a short scale, but the available
            # evidence does not establish its public-to-wire mapping.
            return ()
        return (
            FanMode.AUTO,
            FanMode.QUIET,
            FanMode.LOW,
            FanMode.MEDIUM,
            FanMode.HIGH,
            FanMode.TURBO,
        )

    @property
    def supports_dry_or_clean(self) -> bool:
        """Return whether 0x1201 Internal Self-Clean or Internal Drying is supported."""

        return self.supports_self_clean or self.supports_internal_drying

    @property
    def vertical_vane_modes(self) -> tuple[VanePosition, ...]:
        """Return vertical vane choices supported by the capability set."""

        if (self.values[0] >> 5) == 1:
            modes: tuple[VanePosition, ...] = (VanePosition.AUTO,)
            if self.has_vertical_vane_positions:
                modes += (
                    VanePosition.POS_1,
                    VanePosition.POS_2,
                    VanePosition.POS_3,
                    VanePosition.POS_4,
                    VanePosition.POS_5,
                )
            return modes
        modes = (VanePosition.AUTO, VanePosition.SWING)
        if self.has_vertical_vane_positions:
            modes += (
                VanePosition.POS_1,
                VanePosition.POS_2,
                VanePosition.POS_3,
                VanePosition.POS_4,
                VanePosition.POS_5,
            )
        return modes + (VanePosition.STOP,)

    @property
    def horizontal_vane_modes(self) -> tuple[VanePosition, ...]:
        """Return horizontal vane choices, or none if the dimension is absent."""

        horizontal_bits = _binary_octet(self.values[1])[2:4]
        if horizontal_bits == "00":
            return ()
        if (self.values[0] >> 5) == 1:
            modes: tuple[VanePosition, ...] = (VanePosition.AUTO,)
            if self.has_horizontal_vane_positions:
                modes += (
                    VanePosition.CENTER,
                    VanePosition.FAR_LEFT,
                    VanePosition.MID_LEFT,
                    VanePosition.MID_RIGHT,
                    VanePosition.FAR_RIGHT,
                )
            return modes
        modes = (VanePosition.AUTO, VanePosition.SWING)
        if self.has_horizontal_vane_positions:
            modes += (
                VanePosition.CENTER,
                VanePosition.FAR_LEFT,
                VanePosition.MID_LEFT,
                VanePosition.MID_RIGHT,
                VanePosition.FAR_RIGHT,
                VanePosition.WIDE,
            )
        return modes + (VanePosition.STOP,)

    @property
    def supports_powerful(self) -> bool:
        """Return whether either mode-specific powerful operation is supported."""

        return self.supports_strong_cool or self.supports_strong_heat

    @property
    def preset_modes(self) -> tuple[PresetMode, ...]:
        """Return public comfort presets supplied by the capability set."""

        return self.preset_modes_for_mode(None)

    def preset_modes_for_mode(
        self, mode: HvacMode | None
    ) -> tuple[PresetMode, ...]:
        """Return presets available in the confirmed running mode."""

        modes = [PresetMode.NONE]
        supports_boost = (
            self.supports_powerful
            if mode is None
            else (
                mode == HvacMode.COOL
                and self.supports_strong_cool
                or mode == HvacMode.HEAT
                and self.supports_strong_heat
            )
        )
        if supports_boost:
            modes.append(PresetMode.BOOST)
        if self.supports_sleep:
            modes.append(PresetMode.SLEEP)
        if self.supports_moist_cool:
            modes.append(PresetMode.MOIST_COOL)
        return tuple(modes)

    def decode_temperature(self, raw: int | float) -> float:
        """Scale a raw WARN_SET value using the declared temperature step."""

        return float(raw) * self.temperature_step


@dataclass(frozen=True)
class ConfirmedState:
    """Known confirmed state plus lossless copies of all received properties."""

    power: bool
    mode: HvacMode
    target_temperature: float
    fan: FanMode
    vertical_vane: VanePosition
    horizontal_vane: VanePosition
    boost: bool | None
    sleep: bool | None
    moist_cool: bool | None
    nanoe: bool | None
    alone_nanoe: bool | None
    illumination: bool | None
    aux_heat: bool | None
    self_clean: bool | None = None
    timer_on_enabled: bool | None = None
    timer_on_minutes: int | None = None
    timer_off_enabled: bool | None = None
    timer_off_minutes: int | None = None
    fault_active: bool | None = None
    error_code: str | None = None
    run_forbidden: int | None = None
    humidity: int | None = None
    properties: dict[int, bytes] = field(default_factory=dict)
    unknown_properties: dict[int, bytes] = field(default_factory=dict)

    @property
    def preset_mode(self) -> PresetMode:
        """Return one deterministic public preset for potentially conflicting bits."""

        if self.sleep:
            return PresetMode.SLEEP
        if self.moist_cool:
            return PresetMode.MOIST_COOL
        if self.boost:
            return PresetMode.BOOST
        return PresetMode.NONE

    def with_retained_preset_bits(
        self, previous: ConfirmedState | None
    ) -> ConfirmedState:
        """Retain omitted preset bits without synthesizing raw EPC properties."""

        if previous is None:
            return self
        return replace(
            self,
            boost=previous.boost if 0x6F01 not in self.properties else self.boost,
            sleep=previous.sleep if 0x6D01 not in self.properties else self.sleep,
            moist_cool=(
                previous.moist_cool
                if 0x6E01 not in self.properties
                else self.moist_cool
            ),
        )

    def with_retained_optional_state(
        self, previous: ConfirmedState | None
    ) -> ConfirmedState:
        """Retain omitted optional EPC fields without synthesizing raw properties."""

        if previous is None:
            return self
        retained = self.with_retained_preset_bits(previous)
        return replace(
            retained,
            nanoe=previous.nanoe if 0xF201 not in self.properties else self.nanoe,
            alone_nanoe=(
                previous.alone_nanoe
                if 0xC401 not in self.properties
                else self.alone_nanoe
            ),
            illumination=(
                previous.illumination
                if 0xC101 not in self.properties
                else self.illumination
            ),
            aux_heat=(
                previous.aux_heat if 0x6C01 not in self.properties else self.aux_heat
            ),
            self_clean=(
                previous.self_clean
                if 0x1201 not in self.properties
                else self.self_clean
            ),
            timer_on_enabled=(
                previous.timer_on_enabled
                if 0xC801 not in self.properties
                else self.timer_on_enabled
            ),
            timer_on_minutes=(
                previous.timer_on_minutes
                if 0xC801 not in self.properties
                else self.timer_on_minutes
            ),
            timer_off_enabled=(
                previous.timer_off_enabled
                if 0xC901 not in self.properties
                else self.timer_off_enabled
            ),
            timer_off_minutes=(
                previous.timer_off_minutes
                if 0xC901 not in self.properties
                else self.timer_off_minutes
            ),
            fault_active=(
                previous.fault_active
                if 0x8800 not in self.properties
                else self.fault_active
            ),
            error_code=(
                previous.error_code
                if 0x8400 not in self.properties
                else self.error_code
            ),
            run_forbidden=(
                previous.run_forbidden
                if 0x8400 not in self.properties
                else self.run_forbidden
            ),
            humidity=(
                previous.humidity if 0x7A01 not in self.properties else self.humidity
            ),
        )

    def with_restored_optional_state(
        self, optional: OptionalSwitchState | None
    ) -> ConfirmedState:
        """Seed omitted optional fields from pre-restart storage without synthesizing EPCs."""

        if optional is None:
            return self
        return replace(
            self,
            illumination=(
                optional.illumination
                if 0xC101 not in self.properties and self.illumination is None
                else self.illumination
            ),
            aux_heat=(
                optional.aux_heat
                if 0x6C01 not in self.properties and self.aux_heat is None
                else self.aux_heat
            ),
            self_clean=(
                optional.self_clean
                if 0x1201 not in self.properties and self.self_clean is None
                else self.self_clean
            ),
        )


@dataclass(frozen=True)
class OptionalSwitchState:
    """Validated optional switch state persisted across graceful restarts."""

    illumination: bool | None = None
    aux_heat: bool | None = None
    self_clean: bool | None = None

    @classmethod
    def from_confirmed_state(cls, state: ConfirmedState) -> OptionalSwitchState:
        """Extract confirmed optional switch states safe to persist across restarts."""

        return cls(
            illumination=state.illumination,
            aux_heat=state.aux_heat,
            self_clean=False if state.self_clean is False else None,
        )

    @classmethod
    def from_dict(cls, raw: Any) -> OptionalSwitchState | None:
        """Parse persisted storage defensively; ignore invalid fields or self_clean=True."""

        if not isinstance(raw, dict):
            return None
        illumination = raw.get("illumination")
        aux_heat = raw.get("aux_heat")
        parsed = cls(
            illumination=illumination if isinstance(illumination, bool) else None,
            aux_heat=aux_heat if isinstance(aux_heat, bool) else None,
            self_clean=False if raw.get("self_clean") is False else None,
        )
        return parsed if parsed.to_dict() else None

    def to_dict(self) -> dict[str, bool]:
        """Serialize only non-None fields (self_clean is never persisted as True)."""

        payload: dict[str, bool] = {}
        if self.illumination is not None:
            payload["illumination"] = self.illumination
        if self.aux_heat is not None:
            payload["aux_heat"] = self.aux_heat
        if self.self_clean is False:
            payload["self_clean"] = False
        return payload


_DEVID_PATTERN = re.compile(
    r"^(?P<mac>[0-9A-F]{12})_(?P<category>[0-9A-F]{4})_(?P<model>.+)$"
)


def _require_header(frame: bytes, marker: int, kind: str) -> bytes:
    if len(frame) < 3:
        raise MalformedFrameError(f"{kind} frame is truncated: expected at least 3 bytes, got {len(frame)}")
    if frame[0] != marker:
        raise MalformedFrameError(
            f"expected {kind} frame marker 0x{marker:02X}, got 0x{frame[0]:02X}"
        )
    payload_length = frame[1]
    expected_length = payload_length + 3
    if len(frame) != expected_length:
        raise MalformedFrameError(
            f"{kind} frame length mismatch: declared payload length {payload_length} "
            f"requires {expected_length} total bytes, got {len(frame)}"
        )
    return frame[3:]


def _binary_octet(value: int) -> str:
    return f"{value:08b}"


def decode_capabilities(payload: str | bytes | bytearray | memoryview) -> Capabilities:
    """Decode the six unsigned decimal octets read from ``0xB008``."""

    if isinstance(payload, str):
        text = payload
    else:
        try:
            text = bytes(payload).decode("ascii")
        except UnicodeDecodeError as exc:
            raise MalformedFrameError("capability payload is not ASCII") from exc
    text = text.strip()
    components = text.split(",")
    if len(components) != 6:
        raise MalformedFrameError(
            f"capability payload must contain 6 comma-separated integers, got {len(components)}"
        )
    try:
        values = tuple(int(component, 10) for component in components)
    except ValueError as exc:
        raise MalformedFrameError("capability payload values must be decimal integers") from exc
    if any(value < 0 or value > 255 for value in values):
        raise MalformedFrameError("capability payload values must be in the range 0..255")
    binary_values = tuple(_binary_octet(value) for value in values)
    b0, b1, b2, b3 = binary_values[:4]
    typed_values = (values[0], values[1], values[2], values[3], values[4], values[5])
    return Capabilities(
        values=typed_values,
        temperature_step=1.0 if b0[5] == "0" else 0.5,
        long_fan_scale=b0[6] == "0",
        has_vertical_vane_positions=b1[0:2] != "10",
        has_horizontal_vane_positions=b1[2:4] not in {"00", "10"},
        supports_fresh_air=b1[4:6] != "00",
        supports_nanoe=b1[6] == "1",
        supports_moist_cool=b1[7] == "1",
        supports_strong_cool=b2[0] == "1",
        supports_strong_heat=b2[1] == "1",
        supports_sleep=b2[2] == "1" or b2[3] == "1",
        supports_self_clean=b2[5] == "1",
        supports_internal_drying=b2[4] == "1",
        supports_illumination=b3[2] == "1",
        supports_sterilization=b3[4] == "1",
        supports_aux_heat=b3[5] == "1",
        supports_relative_timer=b3[6] == "1",
    )


_HVAC_MODES = {
    0x41: HvacMode.AUTO,
    0x42: HvacMode.COOL,
    0x43: HvacMode.HEAT,
    0x44: HvacMode.DRY,
    0x45: HvacMode.FAN_ONLY,
}
_FAN_MODES = {
    0x41: FanMode.AUTO,
    0x31: FanMode.QUIET,
    0x32: FanMode.LOW,
    0x33: FanMode.LOW,
    0x34: FanMode.MEDIUM,
    0x35: FanMode.MEDIUM,
    0x36: FanMode.HIGH,
    0x37: FanMode.TURBO,
}
_VERTICAL_VANE = {
    0x40: VanePosition.STOP,
    0x47: VanePosition.SWING,
    0x46: VanePosition.AUTO,
    0x41: VanePosition.POS_1,
    0x44: VanePosition.POS_2,
    0x43: VanePosition.POS_3,
    0x45: VanePosition.POS_4,
    0x42: VanePosition.POS_5,
}
_HORIZONTAL_VANE = {
    0x45: VanePosition.STOP,
    0x44: VanePosition.SWING,
    0x40: VanePosition.AUTO,
    0x43: VanePosition.CENTER,
    0x42: VanePosition.FAR_LEFT,
    0x6C: VanePosition.MID_LEFT,
    0x57: VanePosition.MID_RIGHT,
    0x41: VanePosition.FAR_RIGHT,
    0x61: VanePosition.WIDE,
}
_KNOWN_STATE_EPCS = {
    0x0D01,
    0x1201,
    0x1401,
    0x1E01,
    0x1F01,
    0x6501,
    0x6A01,
    0x6B01,
    0x6C01,
    0x6D01,
    0x6E01,
    0x6F01,
    0x7501,
    0x7601,
    0x7901,
    0x7A01,
    0x7B01,
    0x7F01,
    0x8000,
    0x8400,
    0x8800,
    0xA000,
    0xB000,
    0xB300,
    0xC001,
    0xC101,
    0xC401,
    0xC501,
    0xC601,
    0xC701,
    0xC801,
    0xC901,
    0xCA01,
    0xCC01,
    0xCD01,
    0xCE01,
    0xCF01,
    0xF201,
    0xF401,
}


def _decode_tlvs(payload: bytes, declared_count: int) -> dict[int, bytes]:
    properties: dict[int, bytes] = {}
    offset = 0
    decoded_count = 0
    while offset < len(payload):
        remaining = len(payload) - offset
        if remaining < 3:
            raise MalformedFrameError(
                f"TLV at payload offset {offset} is truncated: need 3 header bytes, got {remaining}"
            )
        epc = int.from_bytes(payload[offset : offset + 2], "big")
        value_length = payload[offset + 2]
        value_start = offset + 3
        value_end = value_start + value_length
        if value_end > len(payload):
            available = len(payload) - value_start
            raise MalformedFrameError(
                f"TLV 0x{epc:04X} at payload offset {offset} is truncated: "
                f"declared value length {value_length}, got {available}"
            )
        properties[epc] = payload[value_start:value_end]
        decoded_count += 1
        offset = value_end
    if decoded_count != declared_count:
        raise MalformedFrameError(
            f"property count mismatch: declared {declared_count}, decoded {decoded_count}"
        )
    return properties


def _optional_property_byte(
    properties: dict[int, bytes], epc: int, label: str
) -> int | None:
    value = properties.get(epc)
    if value is None:
        return None
    if len(value) != 1:
        raise MalformedFrameError(
            f"{label} property 0x{epc:04X} must be 1 byte, got {len(value)}"
        )
    return value[0]


def _mapped_property(mapping: dict[int, Any], raw: int, label: str, epc: int) -> Any:
    try:
        return mapping[raw]
    except KeyError as exc:
        raise MalformedFrameError(
            f"{label} property 0x{epc:04X} has unsupported value 0x{raw:02X}"
        ) from exc


def _decode_diagnostics(properties: dict[int, bytes]) -> tuple[bool | None, str | None, int | None]:
    fault_value = properties.get(0x8800)
    fault_active: bool | None = None
    if fault_value is not None:
        if len(fault_value) != 1:
            raise MalformedFrameError(
                f"fault-status property 0x8800 must be 1 byte, got {len(fault_value)}"
            )
        if fault_value[0] not in (0x41, 0x42):
            raise MalformedFrameError(
                f"fault-status property 0x8800 has unsupported value 0x{fault_value[0]:02X}"
            )
        fault_active = fault_value[0] == 0x41

    error_value = properties.get(0x8400)
    if error_value is None:
        return fault_active, None, None
    if len(error_value) != 10:
        raise MalformedFrameError(
            f"error-code property 0x8400 must be 10 bytes, got {len(error_value)}"
        )
    prefix_byte = error_value[6]
    prefix = chr(prefix_byte) if prefix_byte in (ord("F"), ord("H")) else ""
    code_bytes = error_value[7:9]
    if code_bytes == b"\x00\x00":
        error_code = "0000"
    else:
        try:
            error_code = prefix + code_bytes.decode("ascii")
        except UnicodeDecodeError as exc:
            raise MalformedFrameError("error-code property 0x8400 is not valid ASCII") from exc
    return fault_active, error_code, error_value[9]


def _decode_preset_bit(properties: dict[int, bytes], epc: int) -> bool | None:
    value = properties.get(epc)
    if value is None:
        return None
    if len(value) != 1:
        raise MalformedFrameError(
            f"preset property 0x{epc:04X} must be 1 byte, got {len(value)}"
        )
    if value[0] not in (0, 1):
        raise MalformedFrameError(
            f"preset property 0x{epc:04X} has unsupported value 0x{value[0]:02X}"
        )
    return value[0] == 1


def _decode_boolean_property(
    properties: dict[int, bytes], epc: int, *, label: str, on_bytes: bytes = b"\x01"
) -> bool | None:
    """Decode a feature EPC without synthesizing state from another property."""

    value = properties.get(epc)
    if value is None:
        return None
    if len(value) != len(on_bytes):
        raise MalformedFrameError(
            f"{label} property 0x{epc:04X} must be {len(on_bytes)} byte"
            f"{'s' if len(on_bytes) != 1 else ''}, got {len(value)}"
        )
    if value == on_bytes:
        return True
    if value == bytes(len(on_bytes)):
        return False
    return None


def _decode_illumination(properties: dict[int, bytes]) -> bool | None:
    value = properties.get(0xC101)
    if value is None:
        return None
    if len(value) != 1:
        raise MalformedFrameError(
            f"illumination property 0xC101 must be 1 byte, got {len(value)}"
        )
    if value[0] == 0:
        return True
    if value[0] == 1:
        return False
    return None


def _decode_humidity(properties: dict[int, bytes]) -> int | None:
    value = properties.get(0x7A01)
    if value is None:
        return None
    if len(value) != 1:
        raise MalformedFrameError(
            f"humidity property 0x7A01 must be 1 byte, got {len(value)}"
        )
    raw = value[0]
    if raw == 0xFF:
        return None
    if raw > 100:
        raise MalformedFrameError(
            f"humidity property 0x7A01 has unsupported value 0x{raw:02X}"
        )
    return raw


def _decode_relative_timer(
    properties: dict[int, bytes], epc: int, *, label: str
) -> tuple[bool | None, int | None]:
    value = properties.get(epc)
    if value is None:
        return None, None
    if len(value) != 3:
        raise MalformedFrameError(
            f"{label} property 0x{epc:04X} must be 3 bytes, got {len(value)}"
        )
    enabled = value[0] == 1 if value[0] in (0, 1) else None
    minutes = int.from_bytes(value[1:3], "big")
    return enabled, minutes


def decode_confirmed_state(frame: bytes | bytearray | memoryview) -> ConfirmedState:
    """Decode a complete confirmed-state (``0xA1``) indication."""

    raw = bytes(frame)
    payload = _require_header(raw, 0xA1, "A1")
    properties = _decode_tlvs(payload, raw[2])
    required_fields = (
        (0x8000, "power"),
        (0xB000, "mode"),
        (0xB300, "target-temperature"),
        (0xA000, "fan"),
        (0xF401, "vertical-vane"),
        (0x0D01, "horizontal-vane"),
    )
    required_raw = {
        epc: _optional_property_byte(properties, epc, label)
        for epc, label in required_fields
    }
    missing = [
        f"{label} 0x{epc:04X}"
        for epc, label in required_fields
        if required_raw[epc] is None
    ]

    power_raw = required_raw[0x8000]
    if power_raw is not None and power_raw not in (0x30, 0x31):
        raise MalformedFrameError(f"power property 0x8000 has unsupported value 0x{power_raw:02X}")
    mode_raw = required_raw[0xB000]
    if mode_raw is not None:
        mode = _mapped_property(_HVAC_MODES, mode_raw, "mode", 0xB000)
    fan_raw = required_raw[0xA000]
    if fan_raw is not None:
        fan = _mapped_property(_FAN_MODES, fan_raw, "fan", 0xA000)
    vertical_raw = required_raw[0xF401]
    if vertical_raw is not None:
        vertical_vane = _mapped_property(
            _VERTICAL_VANE, vertical_raw, "vertical-vane", 0xF401
        )
    horizontal_raw = required_raw[0x0D01]
    if horizontal_raw is not None:
        horizontal_vane = _mapped_property(
            _HORIZONTAL_VANE, horizontal_raw, "horizontal-vane", 0x0D01
        )
    fault_active, error_code, run_forbidden = _decode_diagnostics(properties)
    timer_on_enabled, timer_on_minutes = _decode_relative_timer(
        properties, 0xC801, label="power-on timer"
    )
    timer_off_enabled, timer_off_minutes = _decode_relative_timer(
        properties, 0xC901, label="power-off timer"
    )
    if missing:
        raise IncompleteStateError(
            "A1 confirmed-state fragment is missing required properties: "
            + ", ".join(missing)
        )

    assert power_raw is not None
    assert mode_raw is not None
    temperature_raw = required_raw[0xB300]
    assert temperature_raw is not None
    assert fan_raw is not None
    assert vertical_raw is not None
    assert horizontal_raw is not None
    return ConfirmedState(
        power=power_raw == 0x30,
        mode=mode,
        target_temperature=float(temperature_raw),
        fan=fan,
        vertical_vane=vertical_vane,
        horizontal_vane=horizontal_vane,
        boost=_decode_preset_bit(properties, 0x6F01),
        sleep=_decode_preset_bit(properties, 0x6D01),
        moist_cool=_decode_preset_bit(properties, 0x6E01),
        nanoe=_decode_boolean_property(
            properties, 0xF201, label="nanoeX", on_bytes=b"\x20\x00"
        ),
        alone_nanoe=_decode_boolean_property(
            properties, 0xC401, label="standalone nanoeX"
        ),
        illumination=_decode_illumination(properties),
        aux_heat=_decode_boolean_property(
            properties, 0x6C01, label="Auxiliary Heat"
        ),
        self_clean=_decode_boolean_property(
            properties, 0x1201, label="self-clean", on_bytes=b"\x00\x00\x01"
        ),
        timer_on_enabled=timer_on_enabled,
        timer_on_minutes=timer_on_minutes,
        timer_off_enabled=timer_off_enabled,
        timer_off_minutes=timer_off_minutes,
        fault_active=fault_active,
        error_code=error_code,
        run_forbidden=run_forbidden,
        humidity=_decode_humidity(properties),
        properties=properties,
        unknown_properties={
            epc: value for epc, value in properties.items() if epc not in _KNOWN_STATE_EPCS
        },
    )


_HVAC_MODE_BYTES = {
    HvacMode.AUTO: 0x41,
    HvacMode.COOL: 0x42,
    HvacMode.HEAT: 0x43,
    HvacMode.DRY: 0x44,
    HvacMode.FAN_ONLY: 0x45,
}
_FAN_MODE_BYTES = {
    FanMode.AUTO: 0x41,
    FanMode.QUIET: 0x31,
    FanMode.LOW: 0x32,
    FanMode.MEDIUM: 0x34,
    FanMode.HIGH: 0x36,
    FanMode.TURBO: 0x37,
}
_VERTICAL_VANE_BYTES = {value: key for key, value in _VERTICAL_VANE.items()}
_HORIZONTAL_VANE_BYTES = {value: key for key, value in _HORIZONTAL_VANE.items()}


def _tlv(epc: int, value: bytes) -> bytes:
    if len(value) > 0xFF:
        raise ProtocolError(f"property 0x{epc:04X} value is too long: {len(value)} bytes")
    return epc.to_bytes(2, "big") + bytes((len(value),)) + value


def _set_tlv(properties: list[bytes], epc: int, value: bytes) -> None:
    """Set one EPC in command order, replacing a compound command's default."""

    replacement = _tlv(epc, value)
    for index, property_tlv in enumerate(properties):
        if int.from_bytes(property_tlv[:2], "big") == epc:
            properties[index] = replacement
            return
    properties.append(replacement)


@dataclass(frozen=True)
class _ResolvedCommand:
    """Validated, normalized command fields shared by encoding and planning."""

    parsed_mode: HvacMode | None
    parsed_preset: PresetMode | None
    parsed_fan: FanMode | None
    parsed_vertical: VanePosition | None
    parsed_horizontal: VanePosition | None
    preset_mode: HvacMode | None
    encoded_temperature: int | float | None
    temperature_raw: int | None
    active_power_intent: bool
    power: bool | None
    nanoe_only: bool
    effective_mode: HvacMode | None
    effective_power: bool | None


def _resolve_command(
    intent: CommandIntent,
    *,
    confirmed_power: bool | None,
    confirmed_mode: HvacMode | None,
    confirmed_target_temperature: int | float | None,
    confirmed_alone_nanoe: bool | None,
) -> _ResolvedCommand:
    parsed_mode: HvacMode | None = None
    if intent.mode is not None:
        try:
            parsed_mode = HvacMode(intent.mode)
        except ValueError as exc:
            raise ProtocolError(f"unsupported HVAC mode: {intent.mode!r}") from exc

    parsed_preset: PresetMode | None = None
    if intent.preset is not None:
        try:
            parsed_preset = PresetMode(intent.preset)
        except ValueError as exc:
            raise ProtocolError(f"unsupported preset mode: {intent.preset!r}") from exc

    parsed_fan: FanMode | None = None
    if intent.fan is not None:
        try:
            parsed_fan = FanMode(intent.fan)
        except ValueError as exc:
            raise ProtocolError(f"unsupported fan mode: {intent.fan!r}") from exc
    parsed_vertical: VanePosition | None = None
    if intent.vertical_vane is not None:
        try:
            parsed_vertical = VanePosition(intent.vertical_vane)
        except ValueError as exc:
            raise ProtocolError(
                f"unsupported vertical swing mode: {intent.vertical_vane!r}"
            ) from exc
        if parsed_vertical not in _VERTICAL_VANE_BYTES:
            raise ProtocolError(
                f"unsupported vertical swing mode: {intent.vertical_vane!r}"
            )
    parsed_horizontal: VanePosition | None = None
    if intent.horizontal_vane is not None:
        try:
            parsed_horizontal = VanePosition(intent.horizontal_vane)
        except ValueError as exc:
            raise ProtocolError(
                f"unsupported horizontal swing mode: {intent.horizontal_vane!r}"
            ) from exc
        if parsed_horizontal not in _HORIZONTAL_VANE_BYTES:
            raise ProtocolError(
                f"unsupported horizontal swing mode: {intent.horizontal_vane!r}"
            )

    preset_mode = parsed_mode
    if parsed_preset == PresetMode.BOOST:
        preset_mode = parsed_mode or confirmed_mode
        if preset_mode not in (HvacMode.COOL, HvacMode.HEAT):
            raise ProtocolError(
                "boost requires confirmed active Cool or Heat mode"
            )
    elif parsed_preset == PresetMode.MOIST_COOL:
        preset_mode = HvacMode.COOL

    encoded_temperature = intent.target_temperature
    if parsed_preset in (PresetMode.BOOST, PresetMode.MOIST_COOL):
        if encoded_temperature is None:
            encoded_temperature = confirmed_target_temperature
        if encoded_temperature is None:
            raise ProtocolError(
                "a comfort preset requires a confirmed target temperature"
            )
    if (
        parsed_mode is not None
        and parsed_mode != HvacMode.FAN_ONLY
        and encoded_temperature is None
    ):
        encoded_temperature = confirmed_target_temperature
        if encoded_temperature is None:
            raise ProtocolError(
                "a temperature-capable mode change requires a confirmed target temperature"
            )

    temperature_raw: int | None = None
    if encoded_temperature is not None:
        if isinstance(encoded_temperature, bool) or not isinstance(
            encoded_temperature, (int, float)
        ):
            raise ProtocolError("target temperature must be a whole-degree number")
        if not float(encoded_temperature).is_integer():
            raise ProtocolError("target temperature must be a whole degree")
        temperature_raw = int(encoded_temperature)
        if temperature_raw < 16 or temperature_raw > 30:
            raise ProtocolError("target temperature must be in the range 16..30")

    active_preset = parsed_preset not in (None, PresetMode.NONE)
    active_power_intent = (
        parsed_mode is not None
        or temperature_raw is not None
        or (parsed_fan is not None and confirmed_power is not False)
        or active_preset
    )
    has_intent = (
        active_power_intent
        or parsed_fan is not None
        or parsed_vertical is not None
        or parsed_horizontal is not None
        or parsed_preset is not None
        or intent.nanoe is not None
        or intent.illumination is not None
        or intent.aux_heat is not None
        or intent.self_clean is not None
        or intent.timer_on_enabled is not None
        or intent.timer_on_minutes is not None
        or intent.timer_off_enabled is not None
        or intent.timer_off_minutes is not None
    )
    power = intent.power
    if power is None and active_power_intent:
        power = True
    if power is None and not has_intent:
        raise ProtocolError(
            "a command must contain power, mode, temperature, fan, vane, or preset intent"
        )
    if power is False and (active_power_intent or parsed_fan is not None):
        raise ProtocolError(
            "power-off cannot be combined with active mode, temperature, fan, or preset intent"
        )

    nanoe_only = (
        intent.nanoe is not None
        and parsed_mode is None
        and encoded_temperature is None
        and parsed_fan is None
        and parsed_vertical is None
        and parsed_horizontal is None
        and parsed_preset is None
        and power is None
        and intent.aux_heat is None
    )
    ordinary_nanoe_exit = any(
        (
            parsed_mode is not None,
            intent.target_temperature is not None,
            parsed_fan is not None,
            parsed_preset is not None,
        )
    )
    effective_mode = parsed_mode or confirmed_mode
    if parsed_preset == PresetMode.MOIST_COOL:
        effective_mode = HvacMode.COOL
    elif (
        intent.nanoe is not None
        and not ordinary_nanoe_exit
        and intent.power is None
        and (confirmed_alone_nanoe or not confirmed_power)
    ):
        effective_mode = HvacMode.FAN_ONLY

    if intent.self_clean is not None:
        effective_power = False
    elif intent.power is not None:
        effective_power: bool | None = intent.power
    elif (
        parsed_mode is not None
        or intent.target_temperature is not None
        or parsed_preset in (PresetMode.SLEEP, PresetMode.MOIST_COOL)
        or intent.nanoe is True
    ):
        effective_power = True
    else:
        effective_power = confirmed_power

    return _ResolvedCommand(
        parsed_mode=parsed_mode,
        parsed_preset=parsed_preset,
        parsed_fan=parsed_fan,
        parsed_vertical=parsed_vertical,
        parsed_horizontal=parsed_horizontal,
        preset_mode=preset_mode,
        encoded_temperature=encoded_temperature,
        temperature_raw=temperature_raw,
        active_power_intent=active_power_intent,
        power=power,
        nanoe_only=nanoe_only,
        effective_mode=effective_mode,
        effective_power=effective_power,
    )


def _plan_relative_timer(
    enabled: bool | None,
    minutes: int | float | None,
    *,
    confirmed_minutes: int | None,
    label: str,
) -> tuple[bytes, bool, int | None] | None:
    if enabled is None and minutes is None:
        return None
    parsed_minutes: int | None = None
    if minutes is not None:
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
            raise ProtocolError(f"{label} duration must be a whole number of minutes")
        if not float(minutes).is_integer():
            raise ProtocolError(f"{label} duration must be a whole number of minutes")
        parsed_minutes = int(minutes)
        if parsed_minutes < 1 or parsed_minutes > 1440:
            raise ProtocolError(f"{label} duration must be in the range 1..1440 minutes")
    if enabled is False:
        if parsed_minutes is not None:
            raise ProtocolError(f"cannot set {label} duration while disabling the timer")
        wire_minutes = confirmed_minutes if confirmed_minutes is not None else 0
        return b"\x00" + wire_minutes.to_bytes(2, "big"), False, None
    resolved_minutes = parsed_minutes if parsed_minutes is not None else confirmed_minutes
    if resolved_minutes is None or resolved_minutes < 1 or resolved_minutes > 1440:
        raise ProtocolError(f"{label} requires a valid duration in minutes (1..1440)")
    return b"\x01" + resolved_minutes.to_bytes(2, "big"), True, resolved_minutes


def _resolve_aux_heat_carry(
    intent_aux_heat: bool | None,
    confirmed_aux_heat: bool | None,
    *,
    error_message: str,
) -> bool:
    value = intent_aux_heat if intent_aux_heat is not None else confirmed_aux_heat
    if value is None:
        raise ProtocolError(error_message)
    return value


def _encode_resolved_command(
    intent: CommandIntent,
    ctx: _ResolvedCommand,
    *,
    confirmed_power: bool | None = None,
    confirmed_mode: HvacMode | None = None,
    confirmed_target_temperature: int | float | None = None,
    confirmed_nanoe: bool | None = None,
    confirmed_alone_nanoe: bool | None = None,
    confirmed_aux_heat: bool | None = None,
    confirmed_moist_cool: bool | None = None,
    confirmed_self_clean: bool | None = None,
    confirmed_timer_on_minutes: int | None = None,
    confirmed_timer_off_minutes: int | None = None,
    beep: bool = False,
) -> PlannedCommand:
    properties: list[bytes] = []
    expected_mode = ctx.parsed_mode
    expected_temperature = (
        int(intent.target_temperature)
        if intent.target_temperature is not None
        else None
    )
    expected_fan = ctx.parsed_fan
    expected_illumination = intent.illumination
    expected_nanoe = intent.nanoe
    expected_alone_nanoe: bool | None = (
        False if ctx.parsed_mode is not None or ctx.parsed_preset is not None else None
    )
    if ctx.parsed_mode == HvacMode.FAN_ONLY and expected_nanoe is None:
        expected_nanoe = confirmed_nanoe
    expected_power = intent.power
    expected_aux_heat = intent.aux_heat
    expected_self_clean = intent.self_clean
    expected_preset = intent.preset

    if ctx.nanoe_only:
        if confirmed_mode is None or confirmed_power is None:
            raise ProtocolError("nanoeX requires confirmed air-conditioner state")
        # C401=01 is also observed on live hardware during active Fan + nanoeX,
        # and #23 confirmed that ordinary power-off from standalone nanoeX
        # produces the exact same latched state as dedicated standalone-off.
        # Gate the standalone RUN_STATUS=0x31 path on confirmed_power=False so
        # turning nanoeX off in active Fan never powers off the air conditioner.
        standalone = not confirmed_power
        if standalone:
            if not intent.nanoe and not confirmed_alone_nanoe:
                raise ProtocolError("nanoeX is already inactive while powered off")
            properties.extend(
                (
                    _tlv(0x8000, b"\x30" if intent.nanoe else b"\x31"),
                    _tlv(0xB000, bytes((_HVAC_MODE_BYTES[HvacMode.FAN_ONLY],))),
                    _tlv(0xF201, b"\x20\x00"),
                    _tlv(0xC401, b"\x01"),
                )
            )
            expected_power = bool(intent.nanoe)
            expected_mode = HvacMode.FAN_ONLY
            expected_nanoe = True
            expected_alone_nanoe = True
        else:
            properties.extend(
                (
                    _tlv(0x8000, b"\x30"),
                    _tlv(0xB000, bytes((_HVAC_MODE_BYTES[confirmed_mode],))),
                    _tlv(0xF201, b"\x20\x00" if intent.nanoe else b"\x00\x00"),
                    _tlv(0xC401, b"\x00"),
                )
            )
            expected_power = True
            expected_mode = confirmed_mode
            expected_alone_nanoe = False
    elif ctx.parsed_preset == PresetMode.BOOST:
        assert ctx.preset_mode is not None and ctx.temperature_raw is not None
        properties.extend(
            (
                _tlv(0xB000, bytes((_HVAC_MODE_BYTES[ctx.preset_mode],))),
                _tlv(0xB300, bytes((ctx.temperature_raw,))),
                _tlv(0x6C01, b"\x01" if ctx.preset_mode == HvacMode.HEAT else b"\x00"),
                _tlv(0xC401, b"\x00"),
                _tlv(0x6F01, b"\x01"),
                _tlv(0x6E01, b"\x00"),
                _tlv(0x6D01, b"\x00"),
                _tlv(0x8000, b"\x30"),
            )
        )
        expected_mode = ctx.preset_mode
        expected_temperature = ctx.temperature_raw
        expected_power = True
    elif ctx.parsed_preset == PresetMode.MOIST_COOL:
        assert ctx.temperature_raw is not None
        properties.extend(
            (
                _tlv(0x8000, b"\x30"),
                _tlv(0xB000, bytes((_HVAC_MODE_BYTES[HvacMode.COOL],))),
                _tlv(0x6E01, b"\x01"),
                _tlv(0x6F01, b"\x00"),
                _tlv(0x6D01, b"\x00"),
                _tlv(0xC401, b"\x00"),
                _tlv(0xB300, bytes((ctx.temperature_raw,))),
                _tlv(0x6C01, b"\x00"),
            )
        )
        expected_mode = HvacMode.COOL
        expected_temperature = ctx.temperature_raw
        expected_power = True
    elif ctx.parsed_preset == PresetMode.SLEEP:
        properties.extend(
            (
                _tlv(0x6D01, b"\x01"),
                _tlv(0x6F01, b"\x00"),
                _tlv(0x6E01, b"\x00"),
                _tlv(
                    0xA000,
                    bytes((_FAN_MODE_BYTES[ctx.parsed_fan or FanMode.QUIET],)),
                ),
                _tlv(0x8000, b"\x30"),
                _tlv(0xC101, b"\x01"),
            )
        )
        if ctx.parsed_mode is not None:
            properties.append(
                _tlv(0xB000, bytes((_HVAC_MODE_BYTES[ctx.parsed_mode],)))
            )
            if ctx.parsed_mode == HvacMode.HEAT:
                aux_heat_carry = _resolve_aux_heat_carry(
                    intent.aux_heat,
                    confirmed_aux_heat,
                    error_message="Heat mode requires confirmed Auxiliary Heat state",
                )
                properties.append(
                    _tlv(0x6C01, b"\x01" if aux_heat_carry else b"\x00")
                )
            properties.append(_tlv(0xC401, b"\x00"))
        if ctx.temperature_raw is not None:
            properties.append(_tlv(0xB300, bytes((ctx.temperature_raw,))))
        expected_mode = ctx.parsed_mode or confirmed_mode
        if expected_temperature is None and confirmed_target_temperature is not None:
            expected_temperature = int(confirmed_target_temperature)
        expected_fan = ctx.parsed_fan or FanMode.QUIET
        if expected_illumination is None:
            expected_illumination = False
        expected_power = True
    elif ctx.parsed_preset in (None, PresetMode.NONE):
        if ctx.parsed_preset == PresetMode.NONE:
            properties.extend(
                (
                    _tlv(0x6F01, b"\x00"),
                    _tlv(0x6E01, b"\x00"),
                    _tlv(0x6D01, b"\x00"),
                )
            )
            expected_mode = ctx.parsed_mode or confirmed_mode
            if expected_temperature is None and confirmed_target_temperature is not None:
                expected_temperature = int(confirmed_target_temperature)
        if ctx.temperature_raw is not None:
            properties.append(_tlv(0xB300, bytes((ctx.temperature_raw,))))
        if ctx.parsed_fan is not None:
            properties.append(_tlv(0xA000, bytes((_FAN_MODE_BYTES[ctx.parsed_fan],))))
        if ctx.parsed_vertical is not None:
            properties.append(
                _tlv(0xF401, bytes((_VERTICAL_VANE_BYTES[ctx.parsed_vertical],)))
            )
        if ctx.parsed_horizontal is not None:
            properties.append(
                _tlv(0x0D01, bytes((_HORIZONTAL_VANE_BYTES[ctx.parsed_horizontal],)))
            )
        if ctx.power is not None:
            properties.append(_tlv(0x8000, bytes((0x30 if ctx.power else 0x31,))))
        if ctx.parsed_mode is not None:
            properties.append(
                _tlv(0xB000, bytes((_HVAC_MODE_BYTES[ctx.parsed_mode],)))
            )
            if ctx.parsed_mode == HvacMode.FAN_ONLY:
                if confirmed_nanoe is None:
                    raise ProtocolError(
                        "ordinary Fan requires confirmed nanoeX state"
                    )
                properties.append(
                    _tlv(0xF201, b"\x20\x00" if confirmed_nanoe else b"\x00\x00")
                )
            elif ctx.parsed_mode == HvacMode.HEAT:
                aux_heat_carry = _resolve_aux_heat_carry(
                    intent.aux_heat,
                    confirmed_aux_heat,
                    error_message="Heat mode requires confirmed Auxiliary Heat state",
                )
                properties.append(
                    _tlv(0x6C01, b"\x01" if aux_heat_carry else b"\x00")
                )
            if confirmed_moist_cool and ctx.parsed_mode != HvacMode.COOL:
                # Live hardware leaves 6E01=01 active when switching directly
                # from Moist Cool to Heat without an explicit clear (#26).
                _set_tlv(properties, 0x6E01, b"\x00")
                expected_preset = PresetMode.NONE
            properties.append(_tlv(0xC401, b"\x00"))

        if (
            ctx.power is True
            and ctx.parsed_mode is None
            and ctx.parsed_preset in (None, PresetMode.NONE)
            and confirmed_power is False
            and confirmed_mode == HvacMode.HEAT
        ):
            aux_heat_carry = _resolve_aux_heat_carry(
                intent.aux_heat,
                confirmed_aux_heat,
                error_message="power-on in Heat mode requires confirmed Auxiliary Heat state",
            )
            _set_tlv(
                properties,
                0x6C01,
                b"\x01" if aux_heat_carry else b"\x00",
            )
        if intent.aux_heat is not None:
            expected_mode = ctx.parsed_mode or confirmed_mode
        if expected_power is None and ctx.active_power_intent:
            expected_power = True
        if expected_power is None and (
            ctx.parsed_preset == PresetMode.NONE
            or ctx.parsed_fan is not None
            or ctx.parsed_vertical is not None
            or ctx.parsed_horizontal is not None
            or intent.illumination is not None
            or intent.aux_heat is not None
        ):
            expected_power = confirmed_power

    if ctx.parsed_preset is not None and confirmed_alone_nanoe:
        property_epcs = [int.from_bytes(prop[:2], "big") for prop in properties]
        if 0xC401 not in property_epcs:
            properties.append(_tlv(0xC401, b"\x00"))

    if intent.nanoe is not None and not ctx.nanoe_only:
        if ctx.power is False:
            raise ProtocolError("nanoeX cannot be combined with explicit power-off")
        if confirmed_mode is None:
            raise ProtocolError("nanoeX requires a confirmed HVAC mode")
        command_mode = ctx.parsed_mode or ctx.preset_mode or confirmed_mode
        property_epcs = [int.from_bytes(prop[:2], "big") for prop in properties]
        if 0x8000 not in property_epcs:
            properties.append(_tlv(0x8000, b"\x30"))
        if 0xB000 not in property_epcs:
            properties.append(
                _tlv(0xB000, bytes((_HVAC_MODE_BYTES[command_mode],)))
            )
        property_epcs = [int.from_bytes(prop[:2], "big") for prop in properties]
        nanoe_tlv = _tlv(
            0xF201, b"\x20\x00" if intent.nanoe else b"\x00\x00"
        )
        alone_tlv = _tlv(0xC401, b"\x00")
        if 0xF201 in property_epcs:
            nanoe_index = property_epcs.index(0xF201)
            properties[nanoe_index] = nanoe_tlv
        if 0xC401 in property_epcs:
            alone_index = property_epcs.index(0xC401)
            properties[alone_index] = alone_tlv
            if 0xF201 not in property_epcs:
                properties.insert(alone_index, nanoe_tlv)
        else:
            if 0xF201 not in property_epcs:
                properties.append(nanoe_tlv)
            properties.append(alone_tlv)
        expected_power = True
        expected_mode = command_mode
        expected_alone_nanoe = False

    if intent.illumination is not None:
        _set_tlv(
            properties, 0xC101, b"\x00" if intent.illumination else b"\x01"
        )
    if intent.aux_heat is not None:
        _set_tlv(properties, 0x6C01, b"\x01" if intent.aux_heat else b"\x00")
    if intent.self_clean is not None:
        _set_tlv(
            properties,
            0x1201,
            b"\x00\x00\x01" if intent.self_clean else b"\x00\x00\x00",
        )
        expected_power = False
        expected_self_clean = intent.self_clean

    timer_on_planned = _plan_relative_timer(
        intent.timer_on_enabled,
        intent.timer_on_minutes,
        confirmed_minutes=confirmed_timer_on_minutes,
        label="power-on timer",
    )
    expected_timer_on_enabled: bool | None = None
    expected_timer_on_minutes: int | None = None
    if timer_on_planned is not None:
        timer_on_bytes, expected_timer_on_enabled, expected_timer_on_minutes = (
            timer_on_planned
        )
        _set_tlv(properties, 0xC801, timer_on_bytes)

    timer_off_planned = _plan_relative_timer(
        intent.timer_off_enabled,
        intent.timer_off_minutes,
        confirmed_minutes=confirmed_timer_off_minutes,
        label="power-off timer",
    )
    expected_timer_off_enabled: bool | None = None
    expected_timer_off_minutes: int | None = None
    if timer_off_planned is not None:
        timer_off_bytes, expected_timer_off_enabled, expected_timer_off_minutes = (
            timer_off_planned
        )
        _set_tlv(properties, 0xC901, timer_off_bytes)

    if ctx.parsed_preset not in (None, PresetMode.NONE):
        if ctx.parsed_fan is not None and ctx.parsed_preset != PresetMode.SLEEP:
            properties.append(_tlv(0xA000, bytes((_FAN_MODE_BYTES[ctx.parsed_fan],))))
        if ctx.parsed_vertical is not None:
            properties.append(
                _tlv(0xF401, bytes((_VERTICAL_VANE_BYTES[ctx.parsed_vertical],)))
            )
        if ctx.parsed_horizontal is not None:
            properties.append(
                _tlv(0x0D01, bytes((_HORIZONTAL_VANE_BYTES[ctx.parsed_horizontal],)))
            )
    if beep:
        properties.append(_tlv(0xD000, bytes((0x41,))))
    if not properties:
        raise ProtocolError(
            "a command must contain power, climate, or feature intent"
        )

    payload = b"".join(properties)
    if len(payload) > 0xFF:
        raise ProtocolError(f"command payload is too long: {len(payload)} bytes")
    frame = bytes((0xA0, len(payload), len(properties))) + payload

    resulting_power = expected_power if ctx.parsed_mode is None else True
    if (
        resulting_power
        and expected_mode == HvacMode.FAN_ONLY
        and expected_nanoe
    ):
        expected_power = True
        expected_alone_nanoe = True
    resulting_mode = (
        HvacMode.COOL
        if ctx.parsed_preset == PresetMode.MOIST_COOL
        else (ctx.parsed_mode or confirmed_mode)
    )
    if (
        expected_aux_heat is None
        and resulting_mode == HvacMode.HEAT
        and ctx.parsed_preset not in (PresetMode.BOOST, PresetMode.MOIST_COOL)
    ):
        expected_aux_heat = confirmed_aux_heat

    if (
        expected_self_clean is None
        and confirmed_self_clean is True
        and (expected_power is True or resulting_power is True)
    ):
        expected_self_clean = False

    readback_epcs: set[int] = set()
    if intent.aux_heat is not None or ctx.parsed_preset in (
        PresetMode.BOOST,
        PresetMode.MOIST_COOL,
    ):
        readback_epcs.add(0x6C01)
    if intent.illumination is not None or ctx.parsed_preset == PresetMode.SLEEP:
        readback_epcs.add(0xC101)
    if timer_on_planned is not None:
        readback_epcs.add(0xC801)
    if timer_off_planned is not None:
        readback_epcs.add(0xC901)

    return PlannedCommand(
        frame=frame,
        expected=CommandIntent(
            power=expected_power,
            mode=expected_mode,
            target_temperature=expected_temperature,
            fan=expected_fan,
            vertical_vane=intent.vertical_vane,
            horizontal_vane=intent.horizontal_vane,
            preset=expected_preset,
            nanoe=expected_nanoe,
            alone_nanoe=expected_alone_nanoe,
            illumination=expected_illumination,
            aux_heat=expected_aux_heat,
            self_clean=expected_self_clean,
            timer_on_enabled=expected_timer_on_enabled,
            timer_on_minutes=expected_timer_on_minutes,
            timer_off_enabled=expected_timer_off_enabled,
            timer_off_minutes=expected_timer_off_minutes,
        ),
        readback_epcs=frozenset(readback_epcs),
    )


def encode_command(
    intent: CommandIntent,
    *,
    confirmed_power: bool | None = None,
    confirmed_mode: HvacMode | None = None,
    confirmed_target_temperature: int | float | None = None,
    confirmed_nanoe: bool | None = None,
    confirmed_alone_nanoe: bool | None = None,
    confirmed_aux_heat: bool | None = None,
    confirmed_moist_cool: bool | None = None,
    confirmed_timer_on_minutes: int | None = None,
    confirmed_timer_off_minutes: int | None = None,
    beep: bool = False,
) -> bytes:
    """Encode one cohesive intent as a complete ``0xA0`` command frame.

    Mode or temperature intent implicitly includes power-on, matching the
    verified compound command pattern. Fan-only and vane intents preserve
    confirmed power when off unless another field explicitly changes it. This
    function is pure wire encoding; no I/O is done.
    """

    ctx = _resolve_command(
        intent,
        confirmed_power=confirmed_power,
        confirmed_mode=confirmed_mode,
        confirmed_target_temperature=confirmed_target_temperature,
        confirmed_alone_nanoe=confirmed_alone_nanoe,
    )
    return _encode_resolved_command(
        intent,
        ctx,
        confirmed_power=confirmed_power,
        confirmed_mode=confirmed_mode,
        confirmed_target_temperature=confirmed_target_temperature,
        confirmed_nanoe=confirmed_nanoe,
        confirmed_alone_nanoe=confirmed_alone_nanoe,
        confirmed_aux_heat=confirmed_aux_heat,
        confirmed_moist_cool=confirmed_moist_cool,
        confirmed_timer_on_minutes=confirmed_timer_on_minutes,
        confirmed_timer_off_minutes=confirmed_timer_off_minutes,
        beep=beep,
    ).frame


def plan_command(
    intent: CommandIntent,
    *,
    confirmed_state: ConfirmedState,
    capabilities: Capabilities,
    beep: bool = False,
) -> PlannedCommand:
    """Validate intent against capabilities and confirmed state, returning frame + expected readback."""

    if intent.nanoe is not None and not capabilities.supports_nanoe:
        raise ProtocolError("nanoeX is not supported")
    if intent.illumination is not None and not capabilities.supports_illumination:
        raise ProtocolError("panel illumination is not supported")
    if intent.aux_heat is not None and not capabilities.supports_aux_heat:
        raise ProtocolError("Auxiliary Heat is not supported")
    if intent.self_clean is not None and not capabilities.supports_dry_or_clean:
        raise ProtocolError("Internal Self-Clean or Internal Drying is not supported")
    if (
        intent.timer_on_enabled is not None
        or intent.timer_on_minutes is not None
        or intent.timer_off_enabled is not None
        or intent.timer_off_minutes is not None
    ) and not capabilities.supports_relative_timer:
        raise ProtocolError("relative timers are not supported")
    if intent.fan is not None and intent.fan not in capabilities.fan_modes:
        raise ProtocolError(f"unsupported fan mode: {intent.fan!r}")
    if (
        intent.vertical_vane is not None
        and intent.vertical_vane not in capabilities.vertical_vane_modes
    ):
        raise ProtocolError(
            f"unsupported vertical swing mode: {intent.vertical_vane!r}"
        )
    if (
        intent.horizontal_vane is not None
        and intent.horizontal_vane not in capabilities.horizontal_vane_modes
    ):
        raise ProtocolError(
            f"unsupported horizontal swing mode: {intent.horizontal_vane!r}"
        )

    ctx = _resolve_command(
        intent,
        confirmed_power=confirmed_state.power,
        confirmed_mode=confirmed_state.mode,
        confirmed_target_temperature=confirmed_state.target_temperature,
        confirmed_alone_nanoe=confirmed_state.alone_nanoe,
    )
    effective_mode = ctx.effective_mode
    effective_power = ctx.effective_power
    assert effective_mode is not None and effective_power is not None

    if intent.aux_heat is not None and (
        not effective_power or effective_mode != HvacMode.HEAT
    ):
        raise ProtocolError(
            "Auxiliary Heat requires confirmed Heat mode with power on"
        )
    if intent.preset == PresetMode.BOOST and (
        not effective_power
        or effective_mode not in (HvacMode.COOL, HvacMode.HEAT)
    ):
        raise ProtocolError(
            "boost requires the air conditioner to be confirmed active "
            "in Cool or Heat mode"
        )
    if intent.preset is not None and intent.preset not in (
        capabilities.preset_modes_for_mode(effective_mode)
    ):
        raise ProtocolError(f"unsupported preset mode: {intent.preset.value!r}")
    if intent.preset == PresetMode.SLEEP and effective_mode == HvacMode.FAN_ONLY:
        raise ProtocolError("sleep is not supported in fan-only operation")
    if intent.target_temperature is not None and effective_mode == HvacMode.FAN_ONLY:
        raise ProtocolError("target temperature is not available in fan-only mode")

    return _encode_resolved_command(
        intent,
        ctx,
        confirmed_power=confirmed_state.power,
        confirmed_mode=confirmed_state.mode,
        confirmed_target_temperature=confirmed_state.target_temperature,
        confirmed_nanoe=confirmed_state.nanoe,
        confirmed_alone_nanoe=confirmed_state.alone_nanoe,
        confirmed_aux_heat=confirmed_state.aux_heat,
        confirmed_moist_cool=confirmed_state.moist_cool,
        confirmed_self_clean=confirmed_state.self_clean,
        confirmed_timer_on_minutes=confirmed_state.timer_on_minutes,
        confirmed_timer_off_minutes=confirmed_state.timer_off_minutes,
        beep=beep,
    )


def parse_dev_id(dev_id: str) -> Identity:
    """Parse a canonical PAPAGZ DevID into an Identity."""

    match = _DEVID_PATTERN.fullmatch(dev_id)
    if match is None:
        raise MalformedFrameError(f"B1 DevID has an unsupported format: {dev_id!r}")
    raw_mac = match.group("mac")
    mac = ":".join(raw_mac[index : index + 2] for index in range(0, 12, 2))
    return Identity(
        dev_id=dev_id,
        mac=mac,
        category=match.group("category"),
        model=match.group("model"),
    )


def decode_identity(frame: bytes | bytearray | memoryview) -> Identity:
    """Decode a complete identity (``0xB1``) indication."""

    raw = bytes(frame)
    payload = _require_header(raw, 0xB1, "B1")
    if raw[2] != 1:
        raise MalformedFrameError(f"B1 property count must be 1, got {raw[2]}")
    try:
        decoded_payload = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MalformedFrameError("B1 payload is not valid UTF-8") from exc
    try:
        document: Any = json.loads(decoded_payload)
    except json.JSONDecodeError as exc:
        raise MalformedFrameError("B1 payload is not valid JSON") from exc
    if not isinstance(document, dict) or not isinstance(document.get("DevID"), str):
        raise MalformedFrameError("B1 payload must contain a string DevID")
    return parse_dev_id(document["DevID"])
