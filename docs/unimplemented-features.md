# Unimplemented PAPAGZ Protocol Features

This is the single reference for PAPAGZ protocol data and capabilities that are received, stored in diagnostics, or documented in [`docs/panasonic-ble-ha-spec.md`](panasonic-ble-ha-spec.md), but **not yet implemented as Home Assistant entities or controls**.

Per [`docs/adr/0002-entity-model-for-remaining-features.md`](adr/0002-entity-model-for-remaining-features.md), features without a verified write/readback lifecycle stay out of the entity model and remain visible only in opt-in protocol diagnostics (`custom_components/panasonic_papagz_ble/diagnostics.py`) until verified.

---

## 1. Observed on `CS-Y18KT10N` (received in `0xA1`, not exposed)

| Item | Wire source | Current handling in code | What is missing / blocking |
| --- | --- | --- | --- |
| **Sterilization** | `0x6B01` (`STERILIZATION`, 1 byte); `0xB008` `X3[4]` (`supports_sterilization`) | `supports_sterilization` decoded on `Capabilities`; `0x6B01` in `_KNOWN_STATE_EPCS` (raw bytes in `properties`) | Kept unavailable: `CS-Y18KT10N` remote/mini-app expose no Sterilization control, `6B01=01` produces conflicting raw `A1` vs. panel/app state, and `6B01=00` leaves side-effect state active (see [§1.1](#11-sterilization-0x6b01)) |
| **Timers & Device Clock** | `0xC501` (`CURRENT_TIME`), `0xC601` (`BOOT_TIMING` daily), `0xC701` (`SHUTDOWN_TIMING` daily), `0xC801` (relative on), `0xC901` (relative off); `0xB008` `X3[6:8]` | `0xC501`–`0xC901` in `_KNOWN_STATE_EPCS` (raw bytes in `properties`); `0xC801`/`0xC901` verified on `CS-Y18KT10N` (`X3[6:8]="10"`) | No entity model or read/write codec implemented yet; daily schedules (`0xC601`/`0xC701`) and `0xC501` are unsupported/ignored on `CS-Y18KT10N` (see [§1.2](#12-timers-and-device-clock-0xc5010xc901)) |
| **Run Forbidden Flag** | `0x8400` (`ERRORCODE`, byte 9 `runForbidden`) | Decoded into `ConfirmedState.run_forbidden`; shown in opt-in diagnostics | Not exposed as a diagnostic sensor or binary sensor |
| **Standalone nanoeX Marker** | `0xC401` (`ALONE_NANOE`, 1 byte) | Decoded into `ConfirmedState.alone_nanoe`; used internally for command planning/state retention | Not exposed directly (active operation is represented by `climate` + `nanoex` switch) |
| **Model / Capability Metadata** | `0x7F01` (`MODEL_CAP_RAW`, 20 bytes) | In `_KNOWN_STATE_EPCS` (raw bytes in `properties`) | Bytes `0..5` are ASCII `"CS-24\x00"` and bytes `6..11` mirror the 6 `0xB008` capability octets; trailing bytes `12..19` (`00 0A 00 00 00 00 00 00`) are undecoded |
| **Away Dehumidification** | `0xC001` (`OUT_WET`, 1 byte); `0xB008` `X2[7]` | In `_KNOWN_STATE_EPCS` (raw bytes in `properties`); `X2[7]=0` on `CS-Y18KT10N` | Unsupported for `CS-Y18KT10N` (`X2[7]=0`); do not expose merely because `A1` contains a zero-valued EPC |

### 1.1 Sterilization (`0x6B01`)

- **Mini-app wire behavior** (`deviceInfoSub/pages/more/more.js`, `airConditioner.js`):
  - Start sends only `6B01 = 01` + buzzer without `8000` or `B000`:
    ```text
    A0 08 02 6B01 01 01 D000 01 41
    ```
  - Inverse off payload would be `A0 08 02 6B01 01 00 D000 01 41`, **but the mini-app implements no stop branch** for Sterilization: it navigates to the special page without setting `inoperable`, without a title, without a `6B01` stop handler, and with a watcher that checks `DRY_OR_CLEAN` (`1201`) instead of `STERILIZATION` (`6B01`).
- **Hardware-verified behavior on `CS-Y18KT10N` (`X3[4]=1`)**:
  - Neither the physical remote nor the WeChat mini-app exposes a Sterilization control for `CS-Y18KT10N`.
  - Writing `6B01=01` latches `6B01=01` across reconnects and forces `8000=30` (ON), `B000=45` (`fan_only`), `B300=1b` (`27.0 °C`), `A000=37` (`turbo`), `C401=01` (`ALONE_NANOE`), and `0D01=43`, while leaving vertical/horizontal vanes unchanged.
  - **Physical vs. raw `A1` disagreement**: While `A1` reports `0D01=43` (`nanoeX` on), `C401=01`, and `B300=1b` (`27.0 °C`), the unit's physical nanoeX LED is off, its panel shows `°C` with no temperature digits, and the mini-app displays standalone nanoeX with full fan.
  - **Cancellation & HVAC controls**: Writing `6B01=00` is accepted (`6B01` omitted in immediate `A1`, `00` on reconnect) but leaves the unit in `fan_only 27.0 °C turbo` with `C401=01` rather than restoring prior HVAC state. Changing fan (`A000`) is accepted while `6B01=01` remains active; changing HVAC mode (e.g., `heat 22 °C` with `C401=00`) or powering off (`8000=31`) clears `6B01` to `00`.
- **Decision**: Keep Sterilization unavailable in Home Assistant (no entity exposed; `0x6B01` remains in `_KNOWN_STATE_EPCS` for opt-in diagnostics only).

### 1.2 Timers and Device Clock (`0xC501`–`0xC901`)

- **Relative timers (`0xC801` relative on, `0xC901` relative off — hardware-verified on `CS-Y18KT10N`, `X3[6:8]="10"`):**
  - **Wire format:** 3 bytes `<enable:1> <minutes_uint16_be:2>` (`0x01` = enabled, `0x00` = disabled; e.g., `01003c` = enabled, 60 minutes; `000168` = disabled, 360 minutes).
  - **No clock sync required:** Relative timers are accepted with `response=True` without writing `0xC501`, appear immediately in `0xA1`, and persist across reconnects.
  - **Disabling behavior:** Writing `0x00` in byte 0 clears the enable byte to `0x00` while preserving the unit's previously stored minutes (the minutes bytes in a disable write are ignored).
  - **Natural firing behavior:** When `0xC901 = 010001` (1 minute) fires, power transitions to OFF (`0x8000=31`) and `0xA1` reports `0xC801`/`0xC901` as `000168` while OFF; upon powering back ON (`0x8000=30`), `0xC901` reports `000001` (disabled, retaining the last active duration).
- **Daily schedules (`0xC601` `BOOT_TIMING`, `0xC701` `SHUTDOWN_TIMING`) and Device Clock (`0xC501` `CURRENT_TIME`):**
  - Absent from `0xA1` on `CS-Y18KT10N` (`X3[6:8]="10"`, where `X3[6]=1` enables relative timers and `X3[7]=0`).
  - Writes to `0xC501`, `0xC601`, and `0xC701` are ignored on `CS-Y18KT10N` (neither reflected in `0xA1` nor triggered at the scheduled time).
  - **Open hardware verification (other models where `X3[7]=1`):** Verify `0xC501` clock encoding and daily schedule byte order/persistence on hardware that advertises daily schedule support.
- **Home Assistant entity mapping:**
  - Relative timers (`0xC801`/`0xC901`, gated on `X3[6] == "1"`) map cleanly to **`number`** (duration in minutes) + **`switch`** (enable/disable) entities, rather than `time` entities (which represent wall-clock time-of-day).
  - Daily schedules (`0xC601`/`0xC701`, gated on `X3[7] == "1"`) would map to `time` + `switch` entities alongside `0xC501` clock sync.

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
