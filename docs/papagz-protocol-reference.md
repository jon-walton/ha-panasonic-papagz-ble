# Sanitized PAPAGZ BLE Protocol Reference

This document contains only protocol facts needed by the repository implementation. It does not contain vendor source, temporary unpack locations, machine-specific paths, or vendor program contents.

Evidence labels:

- **Observed:** directly captured or checked on a live `CS-Y18KT10N` session.
- **Inferred:** reconstructed from the sanitized source analysis and consistent with observed frames, but not independently exercised for every value.
- **Hardware verification:** deliberately open unless a maintainer completes the separately documented, explicitly human-authorized live workflow. Routine probing remains read-only and automated tests cannot perform it.

## BLE profile

**Observed**:

- Supported advertisement names contain `PAPAGZ-CZ`, `PAPAGZ-CS`, or `PAPAGZ#`.
- Primary service: `0000ff01-0000-1000-8000-00805f9b34fb` (`0xFF01`).
- Command characteristic: `0000b006-0000-1000-8000-00805f9b34fb` (`0xB006`, write). The probe does not use it.
- Indication characteristic: `0000b007-0000-1000-8000-00805f9b34fb` (`0xB007`).
- Capability/read characteristic: `0000b008-0000-1000-8000-00805f9b34fb` (`0xB008`). Reading it triggers the `0xB1` identity and `0xA1` confirmed-state indications.

**Observed read sequence**: connect, subscribe to `0xB007`, read `0xB008`, collect `0xB1` and `0xA1`, stop indications, and disconnect. No pairing or application encryption was observed.

## Frame layout

All enclosing lengths are unsigned bytes. Property EPC bytes are transmitted in their displayed order: for example, EPC `0x8000` is bytes `80 00`.

### `0xB1` identity

```text
B1 | JSON length | 01 | UTF-8 JSON
```

The JSON contains `DevID`. The verified format is `12-hex-MAC_4-hex-category_model`.

**Observed complete golden bytes**:

```text
b12c017b22446576494422203a20224238313244414641343443435f303930305f43532d5931384b5431304e22207d
```

**Observed decoded value**:

```text
DevID:    B812DAFA44CC_0900_CS-Y18KT10N
MAC:      B8:12:DA:FA:44:CC
category: 0900
model:    CS-Y18KT10N
```

### `0xB008` capability payload

The read returns six comma-separated unsigned decimal octets. An observed `CS-Y18KT10N` payload is:

```text
ASCII: 0,83,228,46,0,0
hex:   302c38332c3232382c34362c302c30
```

**Observed for this model**: one-degree temperature steps and the long fan scale.

**Inferred from the capability bits and consistent with the observed model**:

- vertical and horizontal vane positions are present;
- nanoeX, Moist Cool, Powerful, Sleep, Internal Self-Clean, panel illumination, Sterilization, and Auxiliary Heat are present;
- fresh-air support is absent.

This repository decodes only the established bits; a new model still supplies its own capability payload rather than being assumed from its name.

### `0xA1` confirmed state

```text
A1 | TLV payload length | property count | TLV...
TLV = 2-byte EPC | 1-byte value length | value
```

An exact complete observed frame:

```text
a177158000013084000a2a00000b01000000000088000142a0000141b0000143b30001130d0101431201030000006b0101006c0101016d0101006e0101006f0101007f011443532d3234000053e42e0000000a000000000000c0010100c1010100c4010100c80103000168c90103000168f201022000f4010141
```

Its core observed decoding is:

| EPC | Value | Meaning |
| --- | --- | --- |
| `8000` | `30` / `31` | power on / power off |
| `B000` | `41` / `42` / `43` / `44` / `45` | auto / cool / heat / dry / fan-only |
| `B300` | `13` | target 19 °C on this unit |
| `A000` | `41` | automatic fan |
| `F401` | `41` | vertical position 1 |
| `0D01` | `43` | horizontal center |
| `C101` | `00` / `01` | panel lit (public ON) / panel dim (public OFF) |
| `8800` | `42` | no active fault |
| `8400` | `2a00000b010000000000` | error code `0000`, run-forbidden `0` |

A second observed complete frame differs only at `B300` (`14`, 20 °C) and `F401` (`42`, vertical position 5):

```text
a177158000013084000a2a00000b01000000000088000142a0000141b0000143b30001140d0101431201030000006b0101006c0101016d0101006e0101006f0101007f011443532d3234000053e42e0000000a000000000000c0010100c1010100c4010100c80103000168c90103000168f201022000f4010142
```

Unknown EPCs are retained as raw bytes while known state continues to decode. Declared frame length, property count, value length, and required core values are validated. At the fake-GATT/client transaction boundary, a structurally valid but incomplete `A1` fragment is ignored while the transaction waits for a complete state; malformed framing or invalid required values still fails deterministically. Direct decoding reports incomplete fragments as `IncompleteStateError` and malformed input as `MalformedFrameError`.

## `0xA0` command encoding

```text
A0 | TLV payload length | property count | TLV...
```

**Inferred and validated by exact bytes from the sanitized evidence:**

| Intent | Complete frame |
| --- | --- |
| Power on, buzzer | `a0080280000130d0000141` |
| Power off, buzzer | `a0080280000131d0000141` |
| Heat 21 °C, Auxiliary Heat confirmed off, buzzer | `a01806b300011580000130b00001436c010100c4010100d0000141` |
| Heat 21 °C, Auxiliary Heat confirmed on, buzzer | `a01806b300011580000130b00001436c010101c4010100d0000141` |
| Heat 21 °C, Auxiliary Heat confirmed off, no buzzer | `a01405b300011580000130b00001436c010100c4010100` |
| Heat 21 °C, Auxiliary Heat confirmed on, no buzzer | `a01405b300011580000130b00001436c010101c4010100` |
| Power on into confirmed Heat, Auxiliary Heat off, buzzer | `a00c03800001306c010100d0000141` |
| Power on into confirmed Heat, Auxiliary Heat on, buzzer | `a00c03800001306c010101d0000141` |
| Cool mode-only from confirmed 19 °C, power on, no buzzer | `a01004b300011380000130b0000142c4010100` |
| Fan mode, power on, nanoeX confirmed off, buzzer | `a0150580000130b0000145f201020000c4010100d0000141` |
| Fan mode, power on, nanoeX confirmed on, buzzer | `a0150580000130b0000145f201022000c4010100d0000141` |
| Fan mode, power on, nanoeX confirmed off, no buzzer | `a0110480000130b0000145f201020000c4010100` |
| Fan mode, power on, nanoeX confirmed on, no buzzer | `a0110480000130b0000145f201022000c4010100` |
| Temperature-only 21 °C, power on, buzzer | `a00c03b300011580000130d0000141` |

Mode and temperature encode as a compound frame. A mode-only command for a temperature-capable mode includes the confirmed `WARN_SET`, `RUN_STATUS = ON`, the requested `RUN_MODE`, and `ALONE_NANOE = 00`. Entering Heat additionally carries `AUXILIARY_HEAT = 00` or `01` from the prior confirmed latch because omission can turn it on; the same explicit carry-forward is required when powering on into the previously confirmed Heat mode. Ordinary Fan omits `WARN_SET`. The optional buzzer suffix is appended last. Temperature commands accept whole degrees 16 through 30; discovery rejects units that declare a fractional step because fractional writes are not supported.

**Hardware-observed nanoeX state model in Fan:** `C401 = 01` cannot by itself identify a standalone power-off transition. A Heat + nanoeX ON to Fan + nanoeX ON command is one exact frame: `8000=30,B000=45,F201=2000,C401=00,D000=41`. The observed decoded `A1` tuple was `power=ON`, `mode=Fan`, `NANOE=ON`, and `C401=01`; that marker is valid for active Fan + nanoeX ON and must not be interpreted as powered-off standalone state.

From confirmed active Fan with that tuple, nanoeX OFF uses the ordinary active exact compound `8000=30,B000=45,F201=0000,C401=00,D000=41`. The observed decoded confirmation tuple was `power=ON`, `mode=Fan`, `NANOE=OFF`, and `C401=00`. The standalone OFF frame with `RUN_STATUS=31` is used only when the pre-write confirmed state already has `power=OFF`. No intermediate mode-only write is required, and no write is replayed after either a GATT failure or an unmatched readback. Automated tests reconstruct complete frames from these observed tuples in the captured frame envelope.

**Hardware-verified standalone nanoeX round trip (`CS-Y18KT10N`):** From `OFF`, sending `8000=30,B000=45,F201=2000,C401=01,D000=41` powered the physical unit on and confirmed `8000=30,B000=45,F201=2000,C401=01`. Sending dedicated standalone OFF (`8000=31,B000=45,F201=2000,C401=01,D000=41`) powered the unit off and confirmed `8000=31,B000=45,F201=2000,C401=01`, which persisted across BLE disconnect/reconnect in the full 21-property `A1`. Ordinary climate power-off (`8000=31,D000=41`) from active standalone nanoeX produced the exact same post-write and reconnect `A1` bytes. Because active ordinary `Fan + nanoeX` also reports `C401=01`, `protocol.py` gates `RUN_STATUS=31` on `confirmed_power=False`; turning off the `nanoex` switch while `power=True` keeps Fan active with `F201=0000,C401=00`, whereas `climate.turn_off` powers down standalone nanoeX.

A command whose full pre-write `A1` already exactly matches the requested state may be accepted if the firmware emits no post-write `A1`; no write is replayed. A mismatching or malformed post-write state remains unconfirmed. Later full polling can reconcile a pending result, and an unconfirmed command does not count toward radio availability failures because the successful GATT connection proves the transport path was available. Availability fails after three actual read/GATT/transport failures.

`ERRORCODE` (`8400`) stores the error category and digits as ASCII bytes: for example, prefix `48` with digits `31 31` decodes to `H11`, while `46 39 39` decodes to `F99` (not the doubled hexadecimal text `H3131` or `F3939`).

**Hardware verification**: The effectiveness of omitting the `D000 01 41` buzzer suffix, and any discrepancy between raw `B300` readback and the physical display after a live command, remain outside routine automated coverage. The standalone probe is read-only by default. Its write path requires `--allow-live-write`, an exact `DevID`, the original setpoint, and the original power state; rechecks those values on a fresh connection; performs one write only; and stops for a physical-display check. If the original air conditioner was off, its recorded restoration plan has two separately invoked commands: restore the setpoint, then restore power off. See `docs/local-development.md` before any live use.

**Hardware-observed preset conflict and exit matrix (`CS-Y18KT10N`):**

- **Normal ↔ Powerful (`6F01`)**:
  - In Cool: `6F01=01`, `6C01=00`, `6D01=00`, `6E01=00`, fan/target/illumination preserved. Exiting via `none` (`6F01=00`) preserves mode/fan/target/illumination.
  - In Heat: the compound command sets `6F01=01` and `6C01=01` (Auxiliary Heat ON). Exiting via `none` clears `6F01=00` and preserves mode/fan/target/illumination, while `6C01` is omitted in `A1` and Auxiliary Heat remains ON.
  - Switching HVAC mode (`cool -> heat`, `heat -> cool`, `cool -> fan_only`) or powering off (`8000=31`) without an explicit `6F01=00` clear causes the firmware to clear `6F01=00` itself (and `6C01=00` when leaving Heat for Cool).
- **Normal ↔ Comfort Cool (`6E01`)**:
  - In Cool: `6E01=01`, `6F01=00`, `6D01=00`, `6C01=00`, fan/target/illumination preserved. Exiting via `none` clears `6E01=00`.
  - Switching to Dry (`B000=44`) or powering off (`8000=31`) causes the firmware to clear `6E01=00` itself.
  - **Discrepancy:** Switching directly from Comfort Cool (`6E01=01`) to Heat (`B000=43`) without an explicit `6E01=00` clear leaves `6E01=01` active in `A1` while `B000=43`. `plan_command` therefore explicitly emits `6E01=00` and expects `preset=none` when leaving `moist_cool` for a non-Cool mode.
- **Normal ↔ Sleep (`6D01`)**:
  - Entering Sleep sets `6D01=01`, `A000=31` (quiet), and `C101=01` (panel dim/off), while preserving mode, target, and `6C01`.
  - Exiting Sleep via `none`, Powerful, or a mode change (`heat -> cool`, `cool -> fan_only`) clears `6D01=00` and automatically restores `C101=00` (panel lit/on) in `A1`, while `A000` remains `31` (quiet).
  - Powering off (`8000=31`) while in Sleep leaves `6D01=01` and `C101=01` in `A1`; a subsequent power-on (`8000=30`) clears `6D01=00`.
  - **Duplicate Sleep capability bit (`X2[3]`):** On `CS-Y18KT10N` (`0,83,228,46,0,0` -> `X2=11100100`), `X2[2]=1` and `X2[3]=0`, so the second Sleep UI entry is unavailable on this model. Sanitized source inspection confirms both Sleep UI entries read `6D01`, share the exact same outgoing `A0` frames (`6D01=01`, `6F01=00`, `6E01=00`, `A000=31`, `8000=30`, `C101=01`, `7901=00`, `7501=00`, `D000=41` on; `6D01=00`, `8000=30`, `D000=41` off), and have no second protocol discriminator (`AI Sleep` is a separate `X4[3]` feature on `7501`/`7601`, absent on this unit). Home Assistant keeps one stable `sleep` preset (`6D01`) gated on `X2[2] == 1` or `X2[3] == 1`.
- **Direct preset-to-preset transitions**: Using the compound clears (`6F01`/`6E01`/`6D01`), `boost -> moist_cool`, `moist_cool -> sleep`, `sleep -> boost`, and `boost (heat) -> sleep` all confirmed cleanly with no sequence producing multiple simultaneous active preset bits.

**Hardware-verified Internal Self-Clean (`1201`) lifecycle (`CS-Y18KT10N`):**

- **Start (`a00a02120103000001d0000141`)**: From active Heat (`8000=30`, `B000=43`, `B300=16`), consecutive post-write `A1` frames (17 properties) report `8000=31` (`power=False`) and `1201=000001`, while retaining `B000`, `B300`, `A000`, `0D01`, and `F401`. Physically, the unit beeps, clears the temperature/mode display, closes the vanes, and flashes then steadies the cleaning light across heating/freezing/fan phases (~75–80 minutes).
- **Control interaction while active**:
  - `vertical_vane` (`F401`) and `fan` (`A000`) writes (which omit `8000=30`) update `A1` while `1201=000001` remains active across reconnect; vanes stay physically closed during the cycle and the updated settings take effect when normal operation resumes.
  - Any write containing `8000=30` (such as `target_temperature`, `mode`, or `power=True` from `power=False`) immediately cancels `1201` to `000000`, sets `8000=30`, beeps, turns off the cleaning light, opens the vanes, and resumes normal HVAC operation.
- **Explicit cancellation (`a00a02120103000000d0000141`)**: Immediately clears `1201` to `000000` in post-write and reconnect `A1`, beeps, turns off the cleaning light, and leaves `8000=31` (`power=False`).
- **Automatic completion**: Turns off silently (no beep), turns off the cleaning light, clears `1201` to `000000` in `A1`, and leaves `8000=31` (`power=False`).
- **Entity conclusion**: `1201` has a verified read/write/cancel/completion lifecycle on `CS-Y18KT10N` and is suitable for a capability-gated `switch` entity (`X2[5]` / `supports_self_clean`).

**Hardware-verified `CS-EJ27FS10N` (`32,18,8,6,0,0`):**

- **Capabilities & `0x7F01`**: `b0 = 00100000` (`X0[0] = 1`, `1.0 °C` step, 6-step Long fan scale), `b1 = 00010010` (`X1[0] = 00`, `X1[1] = 01`, `nanoeX = 1`), `b2 = 00001000` (`X2[4] = 1` Internal Drying, `X2[5] = 0`), `b3 = 00000110` (`Aux Heat = 1`, `Relative Timers = 1`), `b4 = 0`, `b5 = 0`. `0x7F01` mirrors the 6 capability octets after ASCII `CS-23\x01`.
- **HVAC & fan modes**: All 5 HVAC modes (`auto`, `cool`, `heat`, `dry`, `fan_only`) and all 6 Long-scale fan speeds (`auto`, `quiet`, `low`, `medium`, `high`, `turbo`) are accepted and confirmed in `0xA1`.
- **Vanes (`0xF401`, `0x0D01`)**: `0xF401` accepts `auto` (`0x46`) and `pos_1..pos_5` (`0x41..0x45`) while ignoring `swing` (`0x47`) and `stop` (`0x40`). `0x0D01` accepts `auto` (`0x40`), `center` (`0x43`), `far_left` (`0x42`), `mid_left` (`0x6C`), `mid_right` (`0x57`), and `far_right` (`0x41`) while ignoring `swing` (`0x44`), `wide` (`0x61`), and `stop` (`0x45`).
- **Internal Drying (`0x1201`, `X2[4]=1`)**: Shares the `0x1201` (`000001` / `000000`) start, cancel, and `8000=30` power-on cancellation lifecycle verified on `CS-Y18KT10N`.
- **Unsupported features**: `0x6F01` (Powerful), `0x6E01` (Moist Cool), and `0xC101` (Panel Illumination) writes are ignored by firmware.
- **Post-write indications**: Commands typically emit an initial `0xA1` (~0.1–0.3 s) carrying pre-update state followed by the confirmed `0xA1` (~0.6–1.5 s).

**Hardware-verified relative timers (`C801` / `C901`) (`CS-Y18KT10N`, `X3[6:8]="10"`):**

- **Wire format**: 3 bytes `<enable:1> <minutes_uint16_be:2>` (`0x01` = enabled, `0x00` = disabled; e.g., `01003c` = enabled, 60 minutes; `000168` = disabled, 360 minutes).
- **No clock sync required**: Accepted without `0xC501`, reflected immediately in `0xA1`, and persisted across reconnects.
- **Disabling**: Writing `0x00` in byte 0 clears the enable byte to `0x00` while ignoring the minutes bytes in the disable write and preserving the unit's previously stored minutes.
- **Natural firing**: When `0xC901 = 010001` (1 minute) fires, power transitions to OFF (`0x8000=31`) and `0xA1` reports `0xC801`/`0xC901` as `000168` while OFF; upon powering back ON (`0x8000=30`), `0xC901` reports `000001` (disabled, retaining the last active duration).
