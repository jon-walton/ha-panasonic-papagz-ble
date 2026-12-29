# Unimplemented PAPAGZ Protocol Features

This is the single reference for PAPAGZ protocol data and capabilities that are received, stored in diagnostics, or documented in [`docs/panasonic-ble-ha-spec.md`](panasonic-ble-ha-spec.md), but **not yet implemented as Home Assistant entities or controls**.

Per [`docs/adr/0002-entity-model-for-remaining-features.md`](adr/0002-entity-model-for-remaining-features.md), features without a verified write/readback lifecycle stay out of the entity model and remain visible only in opt-in protocol diagnostics (`custom_components/panasonic_papagz_ble/diagnostics.py`) until verified.

---

## 1. Observed on `CS-Y18KT10N` (received in `0xA1`, not exposed)

| Item | Wire source | Current handling in code | What is missing / blocking |
| --- | --- | --- | --- |
| **Internal Self-Clean / Drying** | `0x1201` (`DRY_OR_CLEAN`, 3 bytes); `0xB008` `X2[5]` (`supports_self_clean`), `X2[4]` (clean vs. dry) | `supports_self_clean` decoded on `Capabilities`; `0x1201` in `_KNOWN_STATE_EPCS` (raw bytes in `properties`) | Needs hardware verification of active `A1` state, `RUN_STATUS`/`RUN_MODE` side effects, completion, cancellation, and control exclusivity (see [§1.1](#11-internal-self-clean-0x1201)) |
| **Sterilization** | `0x6B01` (`STERILIZATION`, 1 byte); `0xB008` `X3[4]` (`supports_sterilization`) | `supports_sterilization` decoded on `Capabilities`; `0x6B01` in `_KNOWN_STATE_EPCS` (raw bytes in `properties`) | Mini-app UI flow has no stop branch and inconsistent locking; needs hardware verification of lifecycle and cancellation (see [§1.2](#12-sterilization-0x6b01)) |
| **Timers & Device Clock** | `0xC501` (`CURRENT_TIME`), `0xC601` (`BOOT_TIMING` daily), `0xC701` (`SHUTDOWN_TIMING` daily), `0xC801` (relative on), `0xC901` (relative off); `0xB008` `X3[6:8]` | `0xC501`–`0xC901` in `_KNOWN_STATE_EPCS` (raw bytes in `properties`); `0xC801`/`0xC901` observed as `000168` | No entity model or read/write codec implemented; needs live `A1` round-trip verification (see [§1.3](#13-timers-and-device-clock-0xc5010xc901)) |
| **Run Forbidden Flag** | `0x8400` (`ERRORCODE`, byte 9 `runForbidden`) | Decoded into `ConfirmedState.run_forbidden`; shown in opt-in diagnostics | Not exposed as a diagnostic sensor or binary sensor |
| **Standalone nanoeX Marker** | `0xC401` (`ALONE_NANOE`, 1 byte) | Decoded into `ConfirmedState.alone_nanoe`; used internally for command planning/state retention | Not exposed directly (active operation is represented by `climate` + `nanoex` switch) |
| **Model / Capability Metadata** | `0x7F01` (`MODEL_CAP_RAW`, 20 bytes) | In `_KNOWN_STATE_EPCS` (raw bytes in `properties`) | Bytes `0..5` are ASCII `"CS-24\x00"` and bytes `6..11` mirror the 6 `0xB008` capability octets; trailing bytes `12..19` (`00 0A 00 00 00 00 00 00`) are undecoded |
| **Away Dehumidification** | `0xC001` (`OUT_WET`, 1 byte); `0xB008` `X2[7]` | In `_KNOWN_STATE_EPCS` (raw bytes in `properties`); `X2[7]=0` on `CS-Y18KT10N` | Unsupported for `CS-Y18KT10N` (`X2[7]=0`); do not expose merely because `A1` contains a zero-valued EPC |

### 1.1 Internal Self-Clean (`0x1201`)

- **Mini-app wire behavior** (`deviceInfoSub/pages/more/more.js`, `airConditioner.js`, `utils/util.js`):
  - Capability `X2[4] == 0` selects Internal Self-Clean (`内部洁净`); `X2[4] == 1` selects Drying (`干燥`).
  - Start sends only `1201 = 000001` (`ON_2`) + buzzer (note: `staticMap.DRY_OR_CLEAN` has an unused `010000` literal, but the actual send path and `A1` read value use `000001` / `000000`):
    ```text
    A0 0A 02 1201 03 000001 D000 01 41
    ```
  - Stop sends only `1201 = 000000` (`OFF_2`) + buzzer:
    ```text
    A0 0A 02 1201 03 000000 D000 01 41
    ```
  - Neither start nor stop writes `8000` (`RUN_STATUS`) or `B000` (`RUN_MODE`).
- **UI exclusivity**: When `1201 == 1`, the mini-app navigates to an exclusive special page (`inoperable = true`), hiding normal mode/temperature/fan controls while keeping vane controls and the stop action available. It is not verified whether the unit's firmware itself rejects normal HVAC writes during Self-Clean.
- **Open hardware verification**: Collect consecutive `A1` frames before start, after `1201=000001`, and after automatic/manual completion; record `8000`, `B000`, fan/vane values, duration, cancellation behavior, and physical unit behavior.

### 1.2 Sterilization (`0x6B01`)

- **Mini-app wire behavior** (`deviceInfoSub/pages/more/more.js`, `airConditioner.js`):
  - Start sends only `6B01 = 01` + buzzer without `8000` or `B000`:
    ```text
    A0 08 02 6B01 01 01 D000 01 41
    ```
  - Inverse off payload would be `A0 08 02 6B01 01 00 D000 01 41`, **but the mini-app implements no stop branch** for Sterilization: it navigates to the special page without setting `inoperable`, without a title, without a `6B01` stop handler, and with a watcher that checks `DRY_OR_CLEAN` (`1201`) instead of `STERILIZATION` (`6B01`).
- **Open hardware verification**: Determine whether `6B01=01` is finite or latched, whether `6B01=00` cancels it, what `8000`/`B000` become while active, and whether normal HVAC controls are affected.

### 1.3 Timers and Device Clock (`0xC501`–`0xC901`)

- **Mini-app wire behavior** (`timing/timing.js`, `timingSetUp/timingSetUp.js`):
  - `0xC601` (daily on), `0xC701` (daily off), `0xC801` (relative on), and `0xC901` (relative off) encode 3-byte values with an enable byte + hex minutes (e.g. observed `000168` = disabled, 360 minutes).
  - `0xC501` carries the device clock.
- **Open hardware verification**: Run a live `A1` round-trip on one relative timer and one daily schedule to verify byte order, whether `0xC501` clock sync is required, enable-bit placement, and persistence.

---

## 2. Other-Model EPCs (in `_KNOWN_STATE_EPCS` / spec, absent on `CS-Y18KT10N`)

These properties are listed in `_KNOWN_STATE_EPCS` (`custom_components/panasonic_papagz_ble/protocol.py`) so they are preserved in `ConfirmedState.properties` rather than flagged as unknown, but are not decoded or exposed:

| Feature | EPC(s) | Capability bit (`0xB008`) | Notes |
| --- | --- | --- | --- |
| **Fresh Air / ERV** | `0x1E01` (`NEW_WIND_MODEL`), `0x1F01` (`NEW_WIND`), `0xCA01` (`ALONE_NEW_WIND`) | `X1[4:6] != "00"` (`supports_fresh_air`) | `supports_fresh_air` is decoded on `Capabilities`, but no entity or command encoding exists |
| **Filter Reminder** | `0x6A01` (`FILTER`, 1 byte) | — | Last 2 bits (`val & 0x03 == 1`) indicate replacement due; write `0x01` to reset |
| **Alternate LED** | `0x1401` (`LED_SET`, 1 byte) | `X3[0]` | Alternate illumination toggle on models where `X3[0] == 1` (instead of `0xC101`) |
| **Oxygen Generator & Sensors** | `0xCC01` (`OXYGEN`), `0xCD01` (`SPACEOXYGEN`), `0xCE01` (`OUTLETOXYGEN`) | `X3[1]` | Switch + 2-byte float concentration sensors |
| **Voice Prompts** | `0x6501` (`VIOCE`, 2 bytes) | `X3[3]` | `0x0100` / `0x0000` |
| **UVC Lamp** | `0xCF01` (`UVC`, 1 byte) | `X4[0]` | `0x01` / `0x00` |
| **Long-Distance Airflow** | `0x7901` (`OUTDISTANCE`, 1 byte) | `X4[2]` | `0x01` / `0x00` |
| **AI Sleep & Curve** | `0x7501` (`AIDSLEEP`), `0x7601` (`AIDSLEEPRES`) | `X4[3]` | Toggle + curve selector (`AID1`/`AID2`/`AID3`) |
| **Scene Dehumidify / Comfy Dry** | `0x7B01` (`SCENE_DEHUMIDIFY`, 1 byte) | `X4[4]` | `0x00` Off, `0x01` Quick, `0x02` Comfy (also changes `0xB300` `WARN_SET` to relative offsets `-3..+1`) |

---

## 3. Capability, Framing, and Transport Edge Cases

- **Fractional temperature step (`0.5` °C)**: `Capabilities.temperature_step` is decoded from `0xB008` `X0[5]`, but `validate_route` (`custom_components/panasonic_papagz_ble/client.py`) rejects any unit with `temperature_step != 1.0`.
- **Short 3-step fan scale**: `Capabilities.long_fan_scale` is decoded from `0xB008` `X0[6]`, but `Capabilities.fan_modes` returns `()` when `long_fan_scale` is `False` because the short-scale wire mapping is unverified.
- **Undecoded `0xB008` capability octets**: `values[4]` and `values[5]` (the 5th and 6th integers in the `0xB008` CSV) are stored in `Capabilities.values` without decoding any flags.
- **Fan writes while powered off**: `protocol.py` preserves `confirmed_power=False` when setting fan mode while off (without sending `8000=30`); whether live hardware accepts, ignores, or powers on from a fan-only write while off is unverified (and there is no per-entry option to choose between preserving off vs. powering on).
- **Non-`0xB1`/`0xA1` indications**: `PapagzIndicationCollection.handle` (`custom_components/panasonic_papagz_ble/indication.py`) ignores other frame types such as `0xF1` (password-reset event).
- **BLE advertisement metadata**: `async_discover_papagz` (`custom_components/panasonic_papagz_ble/discovery.py`) only uses `address`, `name`, and `connectable`; RSSI, manufacturer data, and service data are left to Home Assistant's Bluetooth stack.
- **Indoor room temperature**: PAPAGZ units do not report current room temperature in `0xA1` (`native_current_temperature` is `None`); an external HA temperature sensor option is not implemented.

---

## Related Docs

- [`docs/panasonic-ble-ha-spec.md`](panasonic-ble-ha-spec.md) — full EPC and capability bitmask reference
- [`docs/papagz-protocol-reference.md`](papagz-protocol-reference.md) — sanitized `CS-Y18KT10N` captures and hardware-verified behavior
- [`docs/adr/0002-entity-model-for-remaining-features.md`](adr/0002-entity-model-for-remaining-features.md) — policy on gating new entities on verified write lifecycles
