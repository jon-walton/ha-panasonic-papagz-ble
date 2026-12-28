# Sanitized PAPAGZ BLE Protocol Reference

This document contains only protocol facts needed by the repository implementation. It does not contain vendor source, temporary unpack locations, machine-specific paths, or vendor program contents.

Evidence labels:

- **Observed:** directly captured or checked on a live `CS-Y18KT10N` read-only session.
- **Inferred:** reconstructed from the sanitized source analysis and consistent with observed frames, but not independently exercised for every value in ticket #2.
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

**Inferred and validated by exact bytes from the sanitized evidence** (not sent by the ticket #2 probe):

| Intent | Complete frame |
| --- | --- |
| Power on, buzzer | `a0080280000130d0000141` |
| Power off, buzzer | `a0080280000131d0000141` |
| Heat 21 °C, power on, buzzer | `a01405b300011580000130b0000143c4010100d0000141` |
| Heat 21 °C, power on, no buzzer | `a01004b300011580000130b0000143c4010100` |
| Cool mode-only from confirmed 19 °C, power on, no buzzer | `a01004b300011380000130b0000142c4010100` |
| Fan mode, power on, nanoeX explicitly off, buzzer | `a0150580000130b0000145f201020000c4010100d0000141` |
| Temperature-only 21 °C, power on, buzzer | `a00c03b300011580000130d0000141` |

Mode and temperature encode as a compound frame. A mode-only command for a temperature-capable mode includes the confirmed `WARN_SET`, `RUN_STATUS = ON`, the requested `RUN_MODE`, and `ALONE_NANOE = 00`. Ordinary Fan-only omits `WARN_SET` and explicitly includes `NANOE = 0000` before `ALONE_NANOE = 00`. Production evidence showed Heat to Fan succeeds with nanoeX already off, while omitting `F201` from the same transition with nanoeX on caused Fan + nanoeX to read back as `ALONE_NANOE = 01`; the explicit compound clears that coupling without implying standalone Fan operation. The optional buzzer suffix is appended last. Temperature commands in the initial protocol layer accept whole degrees 16 through 30; discovery rejects units that declare a fractional step because fractional writes are not enabled in the first release.

`ERRORCODE` (`8400`) stores the error category and digits as ASCII bytes: for example, prefix `48` with digits `31 31` decodes to `H11`, while `46 39 39` decodes to `F99` (not the doubled hexadecimal text `H3131` or `F3939`).

**Hardware verification**: The effectiveness of omitting the `D000 01 41` buzzer suffix, and any discrepancy between raw `B300` readback and the physical display after a live command, remain outside routine automated coverage. The standalone probe is read-only by default. Its write path requires `--allow-live-write`, an exact `DevID`, the original setpoint, and the original power state; rechecks those values on a fresh connection; performs one write only; and stops for a physical-display check. If the original air conditioner was off, its recorded restoration plan has two separately invoked commands: restore the setpoint, then restore power off. See `docs/local-development.md` before any live use.
