# Panasonic China BLE Air Conditioner Protocol & Home Assistant Integration Specification

## 1. Purpose and Scope

This document specifies the local Bluetooth Low Energy (BLE) GATT protocol used by Panasonic mainland China smart air conditioners controlled by the WeChat mini program `松下空调智控` (AppID `wx18151d8b3f17513f`, package version 21), along with the architecture for a local-only Home Assistant custom integration.

All protocol details below were extracted from the mini program source (`utils/bluetooth.js`, `utils/sendInstruction.js`, `utils/util.js`, `deviceInfoSub/pages/deviceIndex/deviceIndex.js`, `deviceInfoSub/pages/more/more.js`, `deviceInfoSub/pages/airConditioner/airConditioner.js`) and validated with live BLE captures against Panasonic `CS-Y18KT10N` (`KFR-50GW/BpYT10N`) hardware.

### Key Characteristics

- **Fully local and unencrypted:** No BLE pairing/bonding prompt, no handshake, no cloud tokens, and no application-layer encryption or checksums.
- **Password lock is cloud-only:** The mini program's optional password lock (`pwdStatus`) is checked over HTTP against Panasonic's servers and is not enforced by the BLE peripheral.
- **Bidirectional state:** Subscribing to indications on `0xB007` and reading `0xB008` returns a full status frame (`0xA1`) reflecting changes made by the IR remote, the WeChat mini app, or Home Assistant.
- **No indoor room temperature over BLE:** Live `0xA1` frames from `CS-Y18KT10N` do not include an indoor ambient temperature sensor. Home Assistant's `climate` entity should leave `current_temperature` as `None` (or allow the user to bind an optional external HA temperature sensor entity in options).

### Verified Hardware

| Advertised Local Name | DevID (`0xB1` JSON) | Wi-Fi / BLE MAC | Model | Capability CSV (`0xB008`) |
| --- | --- | --- | --- | --- |
| `PAPAGZ-CS-Y18KT10N` | `B812DAFA44CC_0900_CS-Y18KT10N` | `B8:12:DA:FA:44:CC` | `CS-Y18KT10N` | `0,83,228,46,0,0` |
| `PAPAGZ#` | `B812DAFA79BB_0900_CS-Y18KT10N` | `B8:12:DA:FA:79:BB` | `CS-Y18KT10N` | `0,83,228,46,0,0` |

Note on `PAPAGZ#`: When a unit advertises the shortened local name `PAPAGZ#`, its BLE manufacturer data under company ID `0xFFFF` contains the 12-character uppercase ASCII MAC address repeated twice with `\x00\n` terminators (for example, `423831324441464137394242000a423831324441464137394242000a` decodes to `B812DAFA79BB\x00\nB812DAFA79BB\x00\n`).

---

## 2. BLE Discovery and GATT Profile

### Discovery Matching

The mini program matches BLE peripherals whose advertised `local_name` contains any of:

- `PAPAGZ-CZ`
- `PAPAGZ-CS`
- `PAPAGZ#`

### GATT Service and Characteristics

Primary Service UUID: `0000ff01-0000-1000-8000-00805f9b34fb` (`0xFF01`)

| Characteristic UUID | Short ID | Properties | Protocol Role |
| --- | --- | --- | --- |
| `0000b001-0000-1000-8000-00805f9b34fb` | `0xB001` | `read`, `write` | Unused by runtime control (likely Wi-Fi provisioning) |
| `0000b002-0000-1000-8000-00805f9b34fb` | `0xB002` | `read`, `write` | Unused by runtime control |
| `0000b003-0000-1000-8000-00805f9b34fb` | `0xB003` | `read` | Unused by runtime control |
| `0000b006-0000-1000-8000-00805f9b34fb` | `0xB006` | `write` | Outgoing command frames (`0xA0`) |
| `0000b007-0000-1000-8000-00805f9b34fb` | `0xB007` | `indicate` | Incoming identity (`0xB1`), status (`0xA1`), and event (`0xF1`) frames |
| `0000b008-0000-1000-8000-00805f9b34fb` | `0xB008` | `read` | Returns 6-integer ASCII capability CSV; reading it triggers `0xB1` and `0xA1` indications |

### Connection Sequence

1. Establish BLE GATT connection (no pairing required).
2. Enable indications on `0xB007` (`start_notify` in `bleak` enables indications automatically when the characteristic property is `indicate`).
3. Read `0xB008` to obtain the capability CSV string and trigger the unit to emit `0xB1` (identity) and `0xA1` (full state) indications on `0xB007`.
4. Wait for the `0xA1` frame (typically arrives within 1 to 3 seconds).
5. If sending a command, write the `0xA0` frame to `0xB006` (`response=True`) and wait briefly (up to 3 seconds) for the updated `0xA1` indication.
6. Disconnect cleanly.

### Single-Client Constraint and Connection Strategy

The indoor unit's BLE radio is expected to accept only one active GATT client at a time. Holding a permanent connection open can block the WeChat mini app and exhaust ESPHome Bluetooth proxy connection slots.

Recommended strategy for Home Assistant:

- **Connect on demand:** Open a connection for each poll or command transaction, then disconnect when complete.
- **Serialize per device:** Guard every device with an `asyncio.Lock` so concurrent commands or polls do not collide.
- **Use `bleak-retry-connector`:** Call `establish_connection` with the `BLEDevice` resolved via `homeassistant.components.bluetooth.async_ble_device_from_address(hass, address, connectable=True)` so it works transparently across local adapters and ESPHome active Bluetooth proxies.
- **Polling intervals:** Poll every 60 seconds while `RUN_STATUS == ON`, and every 180 to 300 seconds while `OFF`, plus an immediate readback after every write.
- **Command coalescing:** When HA changes multiple fields close together (or switches mode and temperature), batch them into a single `0xA0` multi-property write rather than reconnecting per property.

---

## 3. Binary Wire Protocol

All frames use big-endian unsigned byte lengths, while EPC identifiers follow Panasonic's 2-byte little-endian-style ordering as transmitted on the wire (for example, ECHONET Lite EPC `0x0080` appears on the wire as `80 00`, and `0x01F2` appears as `F2 01`).

### 3.1 Outgoing Command Frame (`0xA0` -> `0xB006`)

```text
+------+-------------+------------+---------------------------------+
| 0xA0 | payload_len | prop_count | TLV_1 | TLV_2 | ... | TLV_N     |
+------+-------------+------------+---------------------------------+
  1 B       1 B           1 B             payload_len bytes
```

Each TLV entry:

```text
+----------+---------+------------------+
| epc_code | val_len | value_bytes      |
+----------+---------+------------------+
    2 B        1 B       val_len bytes
```

- `payload_len`: Total byte length of all concatenated TLVs (`len(frame) - 3`), encoded as 1 unsigned byte (`uint8`).
- `prop_count`: Number of TLV entries in the frame, encoded as 1 unsigned byte (`uint8`).
- **Buzzer suffix (`D000 01 41`):** The mini program appends `D000` (len `01`, value `41` = `BUZZER`) to every `blueWrite` and `blueMoreWrite` call, causing the indoor unit to beep. Make this configurable (`beep_on_command: bool = True` by default) and verify during hardware testing whether omitting `D000` allows silent commands.
- **Implementation note on `prop_count`:** In the mini program's `blueMoreWrite`, `n` is formatted with decimal `toString()` (identical to hex for `n <= 9`). Real firmware `0xA1` frames use standard `uint8` hex (`0x15` = 21 properties). Encode `prop_count` as `uint8` hex (`bytes([len(tlvs)])`), and keep writes compact (typically 1 to 6 properties plus `D000`).

#### Worked Write Examples

- **Power ON (with beep):**
  - TLVs: `(8000, 30)`, `(D000, 41)` -> 2 properties, 8 payload bytes (`0x08`)
  - Hex: `A0 08 02 8000 01 30 D000 01 41`
- **Power OFF (with beep):**
  - TLVs: `(8000, 31)`, `(D000, 41)`
  - Hex: `A0 08 02 8000 01 31 D000 01 41`
- **Set Heat, 21 °C, Power ON (with beep, `circleSteps = 1`):**
  - TLVs: `(8000, 30)`, `(B000, 43)`, `(B300, 15)`, `(D000, 41)` -> 4 properties, 16 payload bytes (`0x10`)
  - Hex: `A0 10 04 8000 01 30 B000 01 43 B300 01 15 D000 01 41`
- **Enable nanoeX while running in Heat (`0x43`) (with beep):**
  - TLVs: `(8000, 30)`, `(B000, 43)`, `(F201, 2000)`, `(C401, 00)`, `(D000, 41)` -> 5 properties, 21 payload bytes (`0x15`)
  - Hex: `A0 15 05 8000 01 30 B000 01 43 F201 02 2000 C401 01 00 D000 01 41`
- **Start Internal Self-Clean (`DRY_OR_CLEAN`, with beep):**
  - TLVs: `(1201, 000001)`, `(D000, 41)` -> 2 properties, 10 payload bytes (`0x0A`)
  - Hex: `A0 0A 02 1201 03 000001 D000 01 41`

### 3.2 Incoming Indication Frames (`0xB007`)

#### Device Identity Frame (`0xB1`)

```text
+------+-----+-------+-------------------------+
| 0xB1 | len | count | UTF-8 JSON payload      |
+------+-----+-------+-------------------------+
  1 B    1 B    1 B          len bytes
```

Example live frame:
`b12c017b22446576494422203a20224238313244414641343443435f303930305f43532d5931384b5431304e22207d`
Decodes bytes `[3:]` to: `{"DevID" : "B812DAFA44CC_0900_CS-Y18KT10N" }`

Parse `DevID` into:
- `mac`: prefix before `_0900_` (`B812DAFA44CC`)
- `category`: `0900`
- `model`: suffix after `_0900_` (`CS-Y18KT10N`)

Use `DevID` (or normalized MAC) as the Home Assistant `config_entry` `unique_id`, because macOS CoreBluetooth exposes random UUIDs rather than hardware MAC addresses.

#### Status Report Frame (`0xA1`)

```text
+------+-------------+------------+---------------------------------+
| 0xA1 | payload_len | prop_count | TLV_1 | TLV_2 | ... | TLV_N     |
+------+-------------+------------+---------------------------------+
  1 B       1 B           1 B             payload_len bytes
```

Parse sequentially over `frame[3 : 3 + payload_len]`. Each TLV is `epc = body[pos : pos + 2]`, `vlen = body[pos + 2]`, `val = body[pos + 3 : pos + 3 + vlen]`. Unknown EPCs must be preserved/ignored gracefully without failing frame parsing.

#### Password Reset Event Frame (`0xF1`)

Ignored by local Home Assistant control.

#### Capability CSV String (`0xB008` read, or fallback indication)

Plain ASCII string of 6 comma-separated unsigned integers (`0,83,228,46,0,0`). Also mirrored inside `A1` TLV `7F01` (bytes `[5:11]` after the ASCII prefix `CS-24`, e.g., `00 53 e4 2e 00 00` = `0, 83, 228, 46, 0, 0`).

---

## 4. EPC Property Reference

### 4.1 Core Climate Properties

| EPC | Key Name | Bytes | Values / Encoding |
| --- | --- | --- | --- |
| `8000` | `RUN_STATUS` | 1 | `0x30` (48) = ON, `0x31` (49) = OFF |
| `B000` | `RUN_MODE` | 1 | `0x41` (65) = Auto, `0x42` (66) = Cool, `0x43` (67) = Heat, `0x44` (68) = Dry, `0x45` (69) = Fan |
| `B300` | `WARN_SET` | 1 | Target temperature = `raw / circleSteps` °C (`16` to `30 °C`). Write `int(round(temp * circleSteps))` as 1 byte (`circleSteps = 1` on `CS-Y18KT10N`, `2` on 0.5 °C units). Exception: in Comfy Dry mode (`7B01 == 2` or legacy comfy dry), values `0x40..0x44` (64..68) map to relative offsets `-3, -2, -1, 0, +1`. |
| `A000` | `WIND_SET` | 1 | `0x41` (65) = Auto, `0x31` (49) = VOL0 (Quiet), `0x32` (50) = VOL1, `0x33` (51) = VOL1_1, `0x34` (52) = VOL2, `0x35` (53) = VOL2_1, `0x36` (54) = VOL3, `0x37` (55) = VOL4. On 6-step ("Long") units like `CS-Y18KT10N`, the mini app writes `AUTO (41), VOL0 (31), VOL1 (32), VOL2 (34), VOL3 (36), VOL4 (37)`. |
| `F401` | `UP_OR_DOWN_WINDSET` | 1 | `0x40` (64) = Stop, `0x47` (71) = Swing, `0x46` (70) = Auto, `0x41` (65) = Pos 1, `0x44` (68) = Pos 2, `0x43` (67) = Pos 3, `0x45` (69) = Pos 4, `0x42` (66) = Pos 5 |
| `0D01` | `LEFT_OR_RIGHT_WINDSET` | 1 | `0x45` (69) = Stop, `0x44` (68) = Swing, `0x40` (64) = Auto, `0x43` (67) = Center (`正对`), `0x42` (66) = Far Left (`最左`), `0x6C` (108) = Mid Left (`偏左`), `0x57` (87) = Mid Right (`偏右`), `0x41` (65) = Far Right (`最右`), `0x61` (97) = Wide (`广域`) |
| `D000` | `BUZZER` | 1 | `0x41` (65) = Beep (write-only suffix appended to commands) |

### 4.2 Feature Switches and Presets

Pay close attention to value byte lengths: several EPCs require 2 or 3 bytes on write.

| EPC | Key Name | Bytes | Read Values | Write ON | Write OFF | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `F201` | `NANOE` | 2 | `0x2000` (8192) = ON, `0x0000` = OFF | `2000` | `0000` | Always write together with `C401` (`ALONE_NANOE`) and current `RUN_STATUS`/`RUN_MODE` (see Section 4.4) |
| `C401` | `ALONE_NANOE` | 1 | `0x01` = nanoe marker, `0x00` = normal marker | `01` | `00` | Interpret with `RUN_STATUS`, `RUN_MODE`, and `F201`: `01` identifies standalone nanoeX in OFF/Fan state, but live Fan confirmation can also report `01` while power is ON and nanoeX is active. The bit alone does not identify standalone operation. |
| `6C01` | `AUXILIARY_HEAT` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Valid only when `RUN_MODE == HEAT` (`0x43`) |
| `1201` | `DRY_OR_CLEAN` | 3 | integer `1` (`000001`) = active, `0` (`000000`) = off | `000001` | `000000` | Internal self-clean (`内部洁净`) when `X2[4] == 0`, or internal drying (`干燥`) when `X2[4] == 1`. On `CS-Y18KT10N`, starting sets `8000=31` (`power=False`) and `1201=000001`; `1201=000000` or auto-completion clears `1201` and leaves `8000=31`; any `8000=30` write cancels `1201` and resumes HVAC. |
| `6F01` | `COLD_OR_HOT` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Powerful Cool (in Cool mode) or Powerful Heat (in Heat mode); mutually exclusive with Sleep and Moist Cool |
| `6E01` | `MOIST_COLD` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Moist Cool (`柔湿制冷`); requires Cool mode, disables Powerful/Sleep/Aux Heat |
| `6D01` | `SLEEP` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Requires power ON; mini app also sets `WIND_SET = VOL0`, `ILLUMINATION = 01`, and disables Powerful/Moist Cool |
| `C101` | `ILLUMINATION` | 1 | `0x00` = panel lit / public ON, `0x01` = panel dim / public OFF | `00` | `01` | Panel display illumination uses inverse wire polarity on the verified `CS-Y18KT10N` |
| `1401` | `LED_SET` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Alternate LED toggle on models where `X3[0] == 1` |
| `6B01` | `STERILIZATION` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Sterilization mode |
| `C001` | `OUT_WET` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Away dehumidification mode |
| `6501` | `VIOCE` | 2 | `1` or `256` (`0x0100`) = ON, `0` = OFF | `0100` | `0000` | Voice prompt on models where `X3[3] == 1` |
| `CF01` | `UVC` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | UVC lamp (`X4[0] == 1`) |
| `7901` | `OUTDISTANCE` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Long-distance airflow (`X4[2] == 1`) |
| `7501` | `AIDSLEEP` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | AI sleep (`X4[3] == 1`) |
| `7601` | `AIDSLEEPRES` | 1 | `0x81` (129) = AID1, `0x00` = AID2, `0x01` = AID3 | `81`/`00`/`01` | - | AI sleep curve selector |
| `7B01` | `SCENE_DEHUMIDIFY` | 1 | `0x00` = OFF, `0x01` = Quick, `0x02` = Comfy | `00`/`01`/`02` | `00` | Scene dehumidify (`X4[4] == 1`) |
| `1E01` | `NEW_WIND_MODEL` | 1 | `0x42` (66) = ON, `0x40` (64) = OFF | `42` | `40` | Fresh air / ERV toggle (`X1[2] != "00"`) |
| `1F01` | `NEW_WIND` | 1 | `0x01` = Low, `0x02` = Med, `0x03` = High | `01`/`02`/`03` | - | Fresh air speed |
| `CA01` | `ALONE_NEW_WIND` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Standalone fresh air |
| `CC01` | `OXYGEN` | 1 | `0x01` = ON, `0x00` = OFF | `01` | `00` | Oxygen generator (`X3[1] == 1`) |

### 4.3 Diagnostic, Sensor, and Timer Properties

| EPC | Key Name | Bytes | Decoding |
| --- | --- | --- | --- |
| `8800` | `ERROR_STATUS` | 1 | `0x42` (66) = OK / no fault, `0x41` (65) = fault active |
| `8400` | `ERRORCODE` | 10 | Hex string `s` (20 hex chars). `s[12:14]`: `"46"` -> `"F"`, `"48"` -> `"H"`, else `""`. `s[14:18]`: if `"0000"`, no error; otherwise two ASCII bytes appended to prefix (for example `"H11"` or `"F99"`). `s[18:20]`: `runForbidden` flag (int). |
| `6A01` | `FILTER` | 1 | Last 2 bits (`val & 0x03`): `1` = filter replacement due. Write `01` to reset filter reminder. |
| `7A01` | `CURRENT_HUMIDITY` | 1 | Relative humidity % (`0..100`); `0xFF` (255) means unavailable/not applicable. |
| `CD01` | `SPACEOXYGEN` | 2 | If `0xFFFF`/`0xFFFE`/`0xFFFD`, special status; else float `f"{b0}.{b1}"`. |
| `CE01` | `OUTLETOXYGEN` | 2 | Same float encoding as `CD01`. |
| `7F01` | `MODEL_CAP_RAW` | 20 | Observed on `CS-Y18KT10N`: ASCII `CS-24` followed by the 6 capability bytes (`00 53 E4 2E 00 00` = `0,83,228,46,0,0`) and trailing metadata. |
| `C501` | `CURRENT_TIME` | - | Device clock |
| `C601`..`C901` | `BOOT_TIMING` / `SHUTDOWN_TIMING` | 3 | Raw hex strings for on/off schedules (for example `000168` = 360 minutes). |

### 4.4 Compound Command Rules (from `more.js` and `deviceIndex.js`)

Replicate these multi-property writes so the indoor unit's firmware accepts state transitions cleanly:

1. **Switching HVAC mode (e.g., Cool/Heat/Dry/Fan):** Send `WARN_SET` (if mode has a temperature), `RUN_STATUS = 0x30`, `RUN_MODE = <target>`, and `ALONE_NANOE = 0x00`. Entering Heat must explicitly carry the prior confirmed `AUXILIARY_HEAT` latch as `6C01 = 00` or `01`; omission enables Auxiliary Heat on observed hardware. The same `AUXILIARY_HEAT` carry-forward applies when powering on into the previously confirmed Heat mode. A hardware-observed Heat + nanoeX ON to Fan transition uses one compound frame carrying `F201=2000` and `C401=00`; the matching decoded readback is active Fan + nanoeX ON + `C401=01`. Treat that marker as valid confirmation only alongside confirmed `RUN_STATUS=ON`. Test fixtures reconstruct complete frames from the observed tuple in the captured frame envelope.
2. **Changing target temperature:** Send `WARN_SET = <encoded_temp>` and `RUN_STATUS = 0x30`.
3. **Changing fan speed:** Send `WIND_SET = <speed>` and `RUN_STATUS = 0x30`.
4. **Toggling nanoeX (`F201`):**
   - While AC is ON (normal mode, including active Fan with `C401=01`): send `RUN_STATUS = 0x30`, `RUN_MODE = <current_mode>`, `NANOE = 2000` (or `0000` to turn off), `ALONE_NANOE = 00`. Keep the nanoeX feature switch available in ordinary Fan. Turning nanoeX OFF from this active state must not send `RUN_STATUS=31`.
   - While AC is OFF (turn ON standalone nanoeX): send `RUN_STATUS = 0x30`, `RUN_MODE = 0x45` (Fan), `NANOE = 2000`, `ALONE_NANOE = 01`.
   - Turning OFF standalone nanoeX: send `RUN_STATUS = 0x31`, `RUN_MODE = 0x45`, `NANOE = 2000`, `ALONE_NANOE = 01` (hardware-verified on `CS-Y18KT10N`: `F201=2000` and `C401=01` remain latched while `RUN_STATUS=31` and persist across reconnect; ordinary `RUN_STATUS=31` power-off from active standalone nanoeX produces the identical `A1` state).
5. **Enabling Powerful (`6F01`):** Set `RUN_MODE` (Cool or Heat), `WARN_SET`, `AUXILIARY_HEAT` (`00` for Cool, `01` for Heat), `ALONE_NANOE = 00`, `COLD_OR_HOT = 01`, `MOIST_COLD = 00`, `SLEEP = 00`, `RUN_STATUS = 30`.
6. **Enabling Moist Cool (`6E01`):** Set `RUN_STATUS = 30`, `RUN_MODE = 42` (Cool), `MOIST_COLD = 01`, `COLD_OR_HOT = 00`, `SLEEP = 00`, `ALONE_NANOE = 00`, `WARN_SET = <cool_temp>`, `AUXILIARY_HEAT = 00`.
7. **Enabling Sleep (`6D01`):** Requires AC ON. Set `SLEEP = 01`, `COLD_OR_HOT = 00`, `MOIST_COLD = 00`, `WIND_SET = 31` (VOL0), `RUN_STATUS = 30`, `ILLUMINATION = 01` (wire value for public panel OFF/dim).

---

## 5. Capability Bitmask Decoding (`0xB008`)

Split the `0xB008` ASCII string by `,` into 6 integers `I[0..5]`. Convert `I[0..4]` to 8-bit zero-padded binary strings `b0..b4` (MSB first, index 0 = bit 7):

| Group | Bit Slices (MSB -> LSB) | Meaning |
| --- | --- | --- |
| `X0` (`b0`) | `[0:3], [3:5], [5:6], [6:7], [7:8]` | `X0[1]` = model type, `X0[2]` = temp step (`0` -> 1 °C, `1` -> 0.5 °C, so `circleSteps = int(X0[2]) + 1`), `X0[3]` = fan scale (`0` -> 6-step Long, `1` -> 3-step Short) |
| `X1` (`b1`) | `[0:2], [2:4], [4:6], [6:7], [7:8]` | `X1[0]` = vertical vane (`"10"` = swing-only, else multi-pos), `X1[1]` = horizontal vane (`"00"` = none, `"10"` = swing-only, else multi-pos), `X1[2]` = fresh air (`"00"` = none), `X1[3]` = nanoeX, `X1[4]` = Moist Cool (`6E01`) |
| `X2` (`b2`) | 8 individual bits `[0]..[7]` | `[0]` Strong Cool, `[1]` Strong Heat, `[2]` Sleep, `[3]` Sleep alt, `[4]` Dry (`1`) vs Self-Clean (`0`), `[5]` Internal Self-Clean (`1201`), `[7]` Away Dry (`C001`) |
| `X3` (`b3`) | `[0], [1], [2], [3], [4], [5], [6:8]` | `[0]` LED (`1401`), `[1]` Oxygen (`CC01`), `[2]` Panel Illumination (`C101`), `[3]` Voice (`6501`), `[4]` Sterilization (`6B01`), `[5]` Aux Heat (`6C01`), `[6]` Timers (`!= "00"`) |
| `X4` (`b4`) | `[0], [1], [2], [3], [4]` | `[0]` UVC (`CF01`), `[2]` Long Distance (`7901`), `[3]` AI Sleep (`7501`), `[4]` Scene Dehumidify (`7B01`) |

### Decoded Capabilities for `CS-Y18KT10N` (`0,83,228,46,0,0`)

- `X0 = 00000000`: 1 °C temperature steps (`circleSteps = 1`), 6-step fan scale (Auto + VOL0..VOL4).
- `X1 = 01010011`: Vertical multi-position, Horizontal multi-position, no ERV/fresh air, **nanoeX supported**, **Moist Cool supported**.
- `X2 = 11100100`: **Strong Cool**, **Strong Heat**, **Sleep**, **Internal Self-Clean (`1201`)** supported; no Away Dry.
- `X3 = 00101110`: **Panel Illumination (`C101`)**, **Sterilization (`6B01`)**, **Auxiliary Heat (`6C01`)**, and Timers supported; no `LED_SET`, no Oxygen, no Voice.
- `X4 = 00000000`: No UVC, no Long Distance, no AI Sleep, no Scene Dehumidify.

### Decoded Capabilities for `CS-EJ27FS10N` (`32,18,8,6,0,0`)

- `X0 = 00100000`: Cabinet/floor-standing vane profile (`X0[0] = 1`), 1 °C temperature steps (`circleSteps = 1`), 6-step fan scale (Auto + VOL0..VOL4).
- `X1 = 00010010`: Vertical multi-position (`X1[0] = "00"`, `auto` and `pos_1..pos_5`; no `swing` or `stop`), Horizontal multi-position (`X1[1] = "01"`, `auto`, `center`, `far_left`, `mid_left`, `mid_right`, `far_right`; no `swing`, `wide`, or `stop`), no ERV/fresh air, **nanoeX supported**, no Moist Cool.
- `X2 = 00001000`: **Internal Drying (`1201`, `X2[4] = 1`)** supported (`X2[5] = 0`); no Strong Cool, no Strong Heat, no Sleep, no Away Dry.
- `X3 = 00000110`: **Auxiliary Heat (`6C01`)** and **Relative Timers (`C801`/`C901`)** supported; no Panel Illumination, no Sterilization, no `LED_SET`, no Oxygen, no Voice.
- `X4 = 00000000`: No UVC, no Long Distance, no AI Sleep, no Scene Dehumidify.

---

## 6. Home Assistant Custom Integration Architecture

### Repository Layout

Suggested domain: `panasonic_papagz_ble` (HACS-compatible).

```text
custom_components/panasonic_papagz_ble/
├── __init__.py          # ConfigEntry setup/unload, coordinator lifecycle
├── manifest.json        # Dependencies: bleak>=0.22, bleak-retry-connector>=3.5, bluetooth
├── const.py             # UUIDs, EPC constants, value maps, default poll intervals
├── protocol.py          # Pure-Python TLV encoder/decoder & capability parser (no HA imports)
├── client.py            # Async Bleak GATT session manager (connect-on-demand + lock)
├── coordinator.py       # DataUpdateCoordinator with adaptive polling (60s ON / 180s OFF)
├── config_flow.py       # Bluetooth discovery + manual setup + options (external temp sensor, beep toggle)
├── climate.py           # ClimateEntity
├── switch.py            # Capability-gated SwitchEntity definitions
├── sensor.py            # Diagnostic sensors (error code, humidity if supported)
├── binary_sensor.py     # Fault status diagnostic sensor
├── strings.json
└── translations/
    └── en.json
tests/
└── test_protocol.py     # Offline unit tests using golden frames in Section 7
```

### `manifest.json` Bluetooth Discovery

```json
{
  "domain": "panasonic_papagz_ble",
  "name": "Panasonic China BLE Air Conditioner",
  "codeowners": [],
  "config_flow": true,
  "dependencies": ["bluetooth_adapters"],
  "documentation": "",
  "iot_class": "local_polling",
  "requirements": ["bleak-retry-connector>=3.5.0"],
  "version": "0.1.0",
  "bluetooth": [
    { "local_name": "PAPAGZ-CS*", "connectable": true },
    { "local_name": "PAPAGZ-CZ*", "connectable": true },
    { "local_name": "PAPAGZ#*", "connectable": true }
  ]
}
```

### Home Assistant Entity Mapping

#### `climate` Entity

- **Supported features:**
  - `TARGET_TEMPERATURE` (`16` to `30 °C`, `target_temperature_step = 1.0` or `0.5` from `circleSteps`)
  - `FAN_MODE`
  - `SWING_MODE` (maps to vertical vane `F401`)
  - `SWING_HORIZONTAL_MODE` (maps to horizontal vane `0D01`, enabled when `X1[1] != "00"`)
  - `PRESET_MODE` (`none`, `boost` -> `6F01`, `sleep` -> `6D01`, plus `moist_cool` -> `6E01` when `X1[4] == "1"`)
  - `TURN_ON`, `TURN_OFF`
- **HVAC modes:** `OFF` (`8000 == 0x31`), `AUTO` (`0x41`), `COOL` (`0x42`), `HEAT` (`0x43`), `DRY` (`0x44`), `FAN_ONLY` (`0x45`).
- **Fan modes (Long scale):** `auto` (`0x41`), `quiet` (`0x31`), `low` (`0x32`), `medium` (`0x34`), `high` (`0x36`), `turbo` (`0x37`). Map incoming `0x33` to `low` and `0x35` to `medium` (matching `deviceIndex.js`).
- **Vertical swing modes (`F401`):** `auto` (`0x46`), `swing` (`0x47`), `pos_1` (`0x41`), `pos_2` (`0x44`), `pos_3` (`0x43`), `pos_4` (`0x45`), `pos_5` (`0x42`), `stop` (`0x40`).
- **Horizontal swing modes (`0D01`):** `auto` (`0x40`), `swing` (`0x44`), `center` (`0x43`), `far_left` (`0x42`), `mid_left` (`0x6C`), `mid_right` (`0x57`), `far_right` (`0x41`), `wide` (`0x61`), `stop` (`0x45`).
- **Optional external temperature sensor:** In OptionsFlow, allow selecting an existing HA `sensor.*` entity (such as a separate room temperature sensor) and mirror its value into `current_temperature` (not yet implemented).

#### `switch` Entities (Capability-Gated)

Create switches dynamically from the decoded `0xB008` capability flags:

- `nanoeX` (`X1[3] == "1"`): reads `F201 == 0x2000`, writes compound `F201` + `C401` payload.
- `Auxiliary Heat` (`X3[5] == "1"`): reads/writes `6C01`; disable or reject when `RUN_MODE != HEAT`.
- `Internal Self-Clean` (`X2[5] == "1"`) or `Internal Drying` (`X2[4] == "1"`): reads/writes 3-byte `1201` (`000001` / `000000`).
- `Panel Illumination` (`X3[2] == "1"`): reads/writes `C101` (or `1401` if `X3[0] == "1"`).
- `Power-on timer` / `Power-off timer` (`X3[6] == "1"`): reads/writes 3-byte `C801` / `C901` (`<enable:1><minutes_uint16_be:2>`), paired with `number` duration entities (`1..1440` minutes).

#### Diagnostic Entities

- `binary_sensor` (`EntityCategory.DIAGNOSTIC`, `BinarySensorDeviceClass.PROBLEM`): Fault active (`8800 == 0x41` or decoded `8400 != "0000"`).
- `binary_sensor` (`EntityCategory.DIAGNOSTIC`, `BinarySensorDeviceClass.PROBLEM`): Run forbidden (`8400` byte 9 `!= 0`).
- `sensor` (`EntityCategory.DIAGNOSTIC`): Fault code string from `8400` (`"OK"` or `"H11"`, etc.).
- `sensor` (`SensorDeviceClass.HUMIDITY`): `7A01`, only exposed if present and `!= 255`.

### ESPHome Bluetooth Proxy Configuration

When an ESP32 Bluetooth proxy is used with Home Assistant, configure ESPHome with `esp-idf` and active Bluetooth proxying:

```yaml
esp32:
  board: esp32dev
  framework:
    type: esp-idf

esp32_ble_tracker:
  scan_parameters:
    active: true

bluetooth_proxy:
  active: true
```

---

## 7. Golden Test Fixtures

Use these exact byte sequences to unit-test `protocol.py`.

### Fixture 1: `B1` Identity Frame (`B8:12:DA:FA:44:CC`)

- **Hex:** `b12c017b22446576494422203a20224238313244414641343443435f303930305f43532d5931384b5431304e22207d`
- **Expected:** `dev_id = "B812DAFA44CC_0900_CS-Y18KT10N"`, `mac = "B8:12:DA:FA:44:CC"`, `model = "CS-Y18KT10N"`

### Fixture 2: `B008` Capability String (`CS-Y18KT10N`)

- **ASCII:** `0,83,228,46,0,0`
- **Expected:** `circle_steps = 1`, `long_fan = True`, `supports_nanoe = True`, `supports_moist_cool = True`, `supports_powerful = True`, `supports_sleep = True`, `supports_self_clean = True`, `supports_illumination = True`, `supports_sterilization = True`, `supports_aux_heat = True`, `supports_fresh_air = False`

### Fixture 3: `A1` Status Frame (`B8:12:DA:FA:44:CC`)

- **Hex:**
  `a177158000013084000a2a00000b01000000000088000142a0000141b0000143b30001130d0101431201030000006b0101006c0101016d0101006e0101006f0101007f011443532d3234000053e42e0000000a000000000000c0010100c1010100c4010100c80103000168c90103000168f201022000f4010141`
- **Expected:**
  - `payload_len = 0x77` (119), `prop_count = 0x15` (21)
  - `power = True` (`0x30`), `mode = HEAT` (`0x43`), `target_temp = 19.0` (`0x13`), `fan = AUTO` (`0x41`)
  - `aux_heat = True`, `nanoe = True` (`0x2000`), `alone_nanoe = False`, `self_clean = False`
  - `vertical_vane = POS_1` (`0x41`), `horizontal_vane = CENTER` (`0x43`)
  - `fault_active = False` (`8800 = 0x42`), `error_code = "0000"`, `run_forbidden = 0`

### Fixture 4: `A1` Status Frame (`B8:12:DA:FA:79:BB`)

- Same as Fixture 3 except `B300 = 0x14` (20.0 °C) and `F401 = 0x42` (vertical `POS_5`).

---

## 8. Open Hardware Verification Items

Items outside routine automated coverage:

1. **Silent writes (no buzzer):** Verify on target hardware whether omitting the trailing `D000 01 41` buzzer TLV applies commands silently without side effects.
2. **Physical display vs. `B300` readback:** Confirm whether any mode (such as Heat eco compensation) introduces a discrepancy between raw `B300` readback and the unit's physical display.
3. **Unimplemented special modes & timers:** See [`docs/unimplemented-features.md`](unimplemented-features.md).

---

## 9. Source Provenance

The protocol analysis was based on an unpacked copy of the Panasonic WeChat mini program and a separate read-only BLE probe. Do not commit unpacked vendor JavaScript or temporary mini-program bundles into this repository.

Key source modules used during the analysis were:

- `modules/utils/bluetooth.js` (BLE discovery, GATT UUIDs, `A0`/`A1`/`B1`/`F1` framing, `0xB008` capability parsing)
- `modules/utils/util.js` (EPC hex tables, value enums, `parseHexCode` / `parseStatus` decoding)
- `modules/utils/sendInstruction.js` (command dispatch wrapper)
- `modules/deviceInfoSub/pages/deviceIndex/deviceIndex.js` (mode, temperature, fan, and vane read/write logic)
- `modules/deviceInfoSub/pages/more/more.js` (feature switches, compound commands, capability gating)
- `modules/deviceInfoSub/pages/airConditioner/airConditioner.js` (additional toggle mappings)
- `modules/components/roundSlider/index.js` (temperature dial step calculation)

