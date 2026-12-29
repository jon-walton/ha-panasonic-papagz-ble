# Remaining PAPAGZ feature semantics

## Scope and evidence

This note is planning evidence only. No production code was changed and no live writes were performed.

Primary sources used:

- the repository's direct-capture/specification documents, [`docs/papagz-protocol-reference.md`](../papagz-protocol-reference.md) and [`docs/panasonic-ble-ha-spec.md`](../panasonic-ble-ha-spec.md); and
- an external unpacked mini-program reference, especially `utils/bluetooth.js`, `utils/sendInstruction.js`, `utils/util.js`, `deviceInfoSub/pages/more/more.js`, `deviceInfoSub/pages/deviceIndex/deviceIndex.js`, `deviceInfoSub/pages/airConditioner/airConditioner.js`, and the timing pages. The unpacked vendor modules are not committed to this repository.

The unpacked modules are minified: the substantive JavaScript is on line 2, so module/function and branch names are more useful locators than line ranges.

Evidence terms:

- **Observed capture** — directly present in the read-only `CS-Y18KT10N` capture documented in the protocol reference.
- **Mini-app source behavior** — direct observation of the vendor mini-program's command construction or UI navigation. This is source evidence, not proof of peripheral response.
- **Firmware inference** — the expected device-side meaning reconstructed from mini-app commands and status parsing.
- **Needs hardware verification** — not established by the read-only capture. A live write plus `A1` readback and, where relevant, physical display/behavior observation is required.

## Executive conclusions

1. **Internal Self-Clean and Sterilization commands are property-only commands.** The mini-app does not add `RUN_STATUS` or `RUN_MODE` when starting either one. Self-Clean has a clear exclusive special-mode UI. Sterilization's UI path is present but internally inconsistent, so a lock of normal HVAC controls is not established for Sterilization.
2. **Standalone nanoeX is an AC fan-only operation, not a separate purifier protocol.** Expected active state is `RUN_STATUS=ON`, `RUN_MODE=FAN`, `NANOE=2000`, `ALONE_NANOE=01`. Turning it off keeps the latter two values latched and changes `RUN_STATUS` to OFF. For Home Assistant, keep it on the climate entity as a nanoeX operation/preset or special mode rather than creating an independent air-purifier device.
3. Capability `0,83,228,46,0,0` exposes useful, source-backed features beyond the basic climate entity: nanoeX, Moist Cool, Powerful Cool/Heat, Sleep (`6D01`, with the alternate Sleep bit `X2[3]=0` on this unit), Internal Self-Clean, Sterilization, panel illumination, Auxiliary Heat, and timers. Their wire mappings are known; several active-state interactions and the inconsistent Sterilization UI branch still need hardware evidence.

## 1. Internal Self-Clean (1201) and Sterilization (6B01)

### 1.1 Internal Self-Clean (`DRY_OR_CLEAN`, EPC `1201`)

#### Command payload

**Mini-app source behavior.** In `deviceInfoSub/pages/more/more.js:2`, `click(index)` handles both special indexes 15 and 11 with only:

```js
[{code: o.DRY_OR_CLEAN, value: N.ON_2}]
```

`utils/util.js:2` defines `ON_2 = "000001"` and `OFF_2 = "000000"`. The same file's `staticMap.DRY_OR_CLEAN` contains an `"010000"` ON literal, but the actual `more.js` start path uses `ON_2`; command implementations should follow the send path and the `000001` read value, not the unused static-map ON literal. For index 15 the page is named “内部洁净” (Internal Self-Clean); capability `X2[4] == 0` selects this meaning, while `X2[4] == 1` uses index 11, “干燥” (drying).

`utils/bluetooth.js:2`, `blueMoreWrite`, appends one buzzer TLV to the list. Therefore the start frame is:

```text
A0 0A 02 1201 03 000001 D000 01 41
```

The repository specification records the same complete frame in [`docs/panasonic-ble-ha-spec.md:114-116`](../panasonic-ble-ha-spec.md#worked-write-examples).

The special page's stop action sends only the inverse property:

```text
1201 03 000000
```

with buzzer:

```text
A0 0A 02 1201 03 000000 D000 01 41
```

This stop branch is in `deviceInfoSub/pages/airConditioner/airConditioner.js:2`, `open()`, for `optionStatus` 15 or 11. It does not add `RUN_STATUS` or `RUN_MODE`.

#### `RUN_STATUS` / `RUN_MODE` effect

- **Mini-app source behavior:** start and stop omit both `8000` and `B000`.
- **Observed capture:** an `A1` frame simultaneously reports `RUN_STATUS=30` (on), `RUN_MODE=43` (Heat), and `1201=000000` (Self-Clean inactive). This proves the self-clean property can coexist with normal HVAC state, but does not capture the active case. See the complete frame in [`docs/papagz-protocol-reference.md:76-93`](../papagz-protocol-reference.md#0xa1-confirmed-state) and the decoded self-clean expectation in [`docs/panasonic-ble-ha-spec.md:370-379`](../panasonic-ble-ha-spec.md#fixture-3-a1-status-frame-unit-1-b812dafa44cc).
- **Firmware inference:** the command itself requests only the `1201` operation. There is no source evidence that the firmware is commanded to write or replace `RUN_STATUS` or `RUN_MODE`.
- **Needs hardware verification:** whether firmware changes either EPC as a side effect while `1201=1`, what status it reports on completion, and whether an active Self-Clean cycle is forcibly cancellable by `1201=000000`.

HA should therefore not synthesize an HVAC off/on or mode transition from the command. It should continue to parse `RUN_STATUS` and `RUN_MODE` from the resulting `A1`.

#### UI locking semantics

**Mini-app source behavior.** After sending the start command, `more.js:2` redirects to `airConditioner/airConditioner?optionStatus=15` (or 11). `airConditioner.js:2` then:

- labels the page Internal Self-Clean or Drying;
- sets `inoperable = true` on load for those two indexes;
- exposes the special page rather than the normal mode/temperature/fan screen;
- watches `DRY_OR_CLEAN` and calls `backPage()` once it is no longer `1`; and
- offers the `open()` action to send `1201=000000`.

Both BLE and Wi-Fi status paths automatically navigate to this special page when `DRY_OR_CLEAN == 1`, selecting index 15 for `X2[4] == 0` (`utils/bluetooth.js:2`, `getStatus`; `utils/util.js:2`, status handling).

That is strong evidence that **the mini-app treats Self-Clean as an exclusive operation and makes normal mode/temperature/fan controls unavailable by replacing the main control page**. It is not evidence that the BLE peripheral itself rejects normal HVAC writes. The special page still implements vane controls, so the source does not justify treating every control—including panel/vane controls—as locked.

**Planning recommendation:** represent `1201=1` as an active operation. It is reasonable for HA to suppress mode/setpoint/fan controls while active to match the vendor UI, but the entity should not claim a physical firmware lock until captured. At minimum, warn/disable rather than silently rewriting `RUN_STATUS` or `RUN_MODE`.

### 1.2 Sterilization (`6B01`)

#### Command payload

**Mini-app source behavior.** `deviceInfoSub/pages/more/more.js:2`, `click(14)`, sends only:

```js
[{code: o.STERILIZATION, value: N.ON}] // 01
```

After `blueMoreWrite` appends the buzzer, the complete start frame is:

```text
A0 08 02 6B01 01 01 D000 01 41
```

The static map gives `00` as the inverse, so a normal off frame would be:

```text
A0 08 02 6B01 01 00 D000 01 41
```

However, the vendor path for index 14 does **not** implement that off command. The protocol map records the EPC and values in [`docs/panasonic-ble-ha-spec.md:179-190`](../panasonic-ble-ha-spec.md#42-feature-switches-and-presets), but the active UI flow is less complete than Self-Clean.

#### `RUN_STATUS` / `RUN_MODE` effect and locking

- **Mini-app source behavior:** start writes neither `RUN_STATUS` nor `RUN_MODE`.
- **Observed capture:** the same on/Heat capture has `6B01=00`, showing the inactive property alongside normal HVAC state. It does not show the active state. The bytes are at the complete frame in [`docs/papagz-protocol-reference.md:76-99`](../papagz-protocol-reference.md#0xa1-confirmed-state).
- **Firmware inference:** no mini-app command requests a run/mode change.
- **Needs hardware verification:** whether `6B01=01` is a latched mode, a finite one-shot operation, or an acknowledgement-like bit; whether it changes `8000`/`B000`; and whether another command cancels it.

The UI evidence is weaker and internally inconsistent:

- `more.js:2` navigates index 14 to the same `airConditioner` special page after sending `6B01=01`;
- `airConditioner.js:2` does not give index 14 a title, does not set `inoperable` for it, and has no `6B01` stop branch in `open()`; and
- its watcher includes index 14 in the exclusive-operation group but tests `DRY_OR_CLEAN`, not `STERILIZATION`.

Therefore the app route suggests intended special-operation handling, but the current JavaScript does not establish dependable Sterilization lock or cancellation semantics. **Do not infer that normal Cool/Heat/Fan controls are unavailable solely from `6B01=1`.**

A needs-info ticket should ask for an active Sterilization `A1` trace, the resulting `8000`/`B000`, duration/completion behavior, and whether a direct `6B01=00` is accepted during operation. It is also useful to test whether the vendor UI's index-14 branch behaves as intended on the installed model.

## 2. Standalone nanoeX while the AC is off

### 2.1 Exact command and expected state

The ordinary on/Heat nanoeX command is explicitly documented as a compound frame in [`docs/panasonic-ble-ha-spec.md:111-113`](../panasonic-ble-ha-spec.md#worked-write-examples): `RUN_STATUS`, current `RUN_MODE`, `NANOE`, `ALONE_NANOE`, then buzzer.

When the main More page's nanoeX item is selected while `shutdown` is true, `deviceInfoSub/pages/more/more.js:2`, `release(1)`, sends:

```text
8000 = 30   RUN_STATUS ON
B000 = 45   RUN_MODE FAN
F201 = 2000 NANOE ON
C401 = 01   ALONE_NANOE ON
CC01 = 00   OXYGEN OFF
7901 = 00   OUTDISTANCE OFF
```

The last two clears are present in the mini-app branch even though this capability says the model has neither Oxygen nor Long Distance support. The exact full vendor-frame shape, including buzzer, is:

```text
A0 1D 07 8000 01 30 B000 01 45 F201 02 2000 C401 01 01 CC01 01 00 7901 01 00 D000 01 41
```

The main device page has a separate, smaller branch when it already recognizes a latched `aloneNanoe` state. `deviceIndex.js:2`, `clickBoot`, power-toggles that state with:

```text
B000 = 45
F201 = 2000
C401 = 01
8000 = 30 | 31
```

Thus the exact core power-on frame is:

```text
A0 15 05 B000 01 45 F201 02 2000 C401 01 01 8000 01 30 D000 01 41
```

and the core power-off frame is:

```text
A0 15 05 B000 01 45 F201 02 2000 C401 01 01 8000 01 31 D000 01 41
```

`RUN_STATUS` and the compound nanoeX rules are also summarized in [`docs/panasonic-ble-ha-spec.md:217-227`](../panasonic-ble-ha-spec.md#44-compound-command-rules-from-morejs-and-deviceindexjs).

### 2.2 Resulting status semantics

**Firmware inference from the two command paths:**

| Operation | `RUN_STATUS` | `RUN_MODE` | `F201 NANOE` | `C401 ALONE_NANOE` |
| --- | --- | --- | --- | --- |
| Standalone nanoeX active | `30` ON | `45` Fan | `2000` ON | `01` |
| Standalone nanoeX power-toggled off | `31` OFF | `45` Fan | `2000` ON | `01` |
| Normal nanoeX attached to a temperature-capable HVAC mode | `30` ON | current HVAC mode | `2000` or `0000` | `00` |
| Normal nanoeX attached to active Fan | `30` ON | `45` Fan | `2000` | `01` |

The mini-app's own UI parsing confirms that `F201=2000` is not sufficient to display nanoeX as operating while off. `more.js:2`, `dataInit`, shows the nanoeX item off when `RUN_STATUS` is OFF even if `NANOE` or `ALONE_NANOE` is set. `deviceIndex.js:2`, `naone`, separately exposes `aloneNanoe` when `ALONE_NANOE=1` and retains the nanoe marker.

Therefore:

```text
active standalone nanoeX =
    RUN_STATUS == ON and
    RUN_MODE == FAN and
    NANOE == 0x2000 and
    ALONE_NANOE == 0x01
```

`F201=2000, C401=01` after `RUN_STATUS=31` is best understood as a latched standalone configuration for the next on command, not an actively running purifier. This explains why the vendor can “turn off” with `F201` still ON.

**Observed capture:** the two units reported `RUN_STATUS=30`, Heat mode, `F201=2000`, and `C401=00`: normal nanoeX enabled during HVAC operation. See [`docs/panasonic-ble-ha-spec.md:373-379`](../panasonic-ble-ha-spec.md#fixture-3-a1-status-frame-unit-1-b812dafa44cc).

**Production-observed decoded tuples:** Heat + nanoeX ON → Fan used one command and confirmed `RUN_STATUS=30`, `RUN_MODE=45`, `F201=2000`, `C401=01`; nanoeX OFF from that active Fan state confirmed `RUN_STATUS=30`, `RUN_MODE=45`, `F201=0000`, `C401=00`; standalone OFF confirmed `RUN_STATUS=31`, `RUN_MODE=45`, `F201=2000`, `C401=01`. The complete raw post-write `A1` bytes were not retained. Those tuples were reconstructed in complete regression fixtures; exact outgoing frames are asserted through fake GATT.

**Hardware-verified standalone nanoeX round trip (`CS-Y18KT10N`, Game Room unit, issue #23):**

- **Normal power-off from Heat + nanoeX ON (`8000=31, D000=41`):** confirmed `8000=31`, `B000=43`, `F201=2000`, `C401=00`.
- **Off → standalone nanoeX ON (`a0150580000130b0000145f201022000c4010101d0000141`):** confirmed `8000=30`, `B000=45`, `F201=2000`, `C401=01`; human-confirmed physical unit turned on.
- **Standalone nanoeX ON → dedicated standalone OFF (`a0150580000131b0000145f201022000c4010101d0000141`):** confirmed `8000=31`, `B000=45`, `F201=2000`, `C401=01`; human-confirmed physical unit turned off.
- **Disconnect/reconnect readback:** 21-property `A1` persisted `8000=31`, `B000=45`, `F201=2000`, `C401=01`, proving `F201=2000` and `C401=01` remain latched while `RUN_STATUS=OFF`.
- **Ordinary climate power-off (`8000=31, D000=41`) from active standalone nanoeX:** produced the exact same 16-property post-write `A1` and 21-property reconnect `A1` byte-for-byte as dedicated standalone OFF (`8000=31`, `B000=45`, `F201=2000`, `C401=01`).
- **HA switch-off caveat:** Because active ordinary `Fan + nanoeX` also reports `C401=01`, `protocol.py` gates `RUN_STATUS=31` on `confirmed_power=False`; toggling the `nanoex` switch off while standalone nanoeX is running currently sends `8000=30, B000=45, F201=0000, C401=00` (keeping Fan running) rather than `8000=31`, while `climate.turn_off` powers down standalone nanoeX cleanly.

### 2.3 Home Assistant model

**Recommendation:** model this as an **AC climate operation with a special standalone mode**, not as a separate air-purifier device.

Reasons grounded in the source:

- power is still `RUN_STATUS`;
- the operation explicitly selects `RUN_MODE=FAN`;
- the same power button handles normal HVAC and standalone nanoeX;
- normal mode selection clears `ALONE_NANOE`; and
- switching nanoeX does not create a separate identity or GATT state model.

A practical HA design is one climate entity plus capability-gated nanoeX control:

- the climate is `FAN_ONLY` while standalone is active;
- an exposed preset/special-mode marker can say `nanoe_standalone` (if the entity design allows it); and
- a nanoeX switch's on-state should require `RUN_STATUS=ON && F201=0x2000`, or preserve a separate “configured/latch” diagnostic. It should not read raw `F201` alone, because the app expects nanoeX to look off after standalone power-off even when `F201` remains `2000`.

An air-purifier-like card or operation is acceptable presentation language, but a separate purifier entity would duplicate the device's actual `RUN_STATUS` and could race the climate entity for BLE commands. A switch/action with special mode is the wire-faithful model.

## 3. Inventory for capability `0,83,228,46,0,0`

The direct ASCII capability is observed in `0xB008`; its binary decoding is documented in [`docs/panasonic-ble-ha-spec.md:234-252`](../panasonic-ble-ha-spec.md#5-capability-bitmask-decoding-0xb008). The sanitized capture confirms the individual inactive/active properties listed below at [`docs/papagz-protocol-reference.md:69-99`](../papagz-protocol-reference.md#0xa1-confirmed-state).

### 3.1 Feature inventory and planning status

| Feature | Capability source / observed state | Mini-app wire behavior | Planning assessment |
| --- | --- | --- | --- |
| Vertical vane multi-position (`F401`) | `X1[0]`; capture `0x41` | Position/swing writes are direct `F401` | **Known.** Good climate entity support; already exercised in status capture, not all write positions. |
| Horizontal vane multi-position (`0D01`) | `X1[1]`; capture `0x43` | Position/swing writes are direct `0D01` | **Known.** Good climate entity support; same write-verification caveat. |
| nanoeX (`F201` / `C401`) | `X1[3]=1`; capture `2000` / `00` | Compound with `8000` and `B000`; standalone also sets `C401=01` | **Known mapping; needs active standalone trace.** See §2. |
| Moist Cool (`6E01`) | `X1[4]=1`; capture `00` | Compound Cool-mode command sets `6E01=1`, clears Powerful/Sleep/Auxiliary Heat and sets normal nanoe mode | **Likely preset.** Useful, but post-command conflict/readback behavior needs hardware verification. [`docs/panasonic-ble-ha-spec.md:229`](../panasonic-ble-ha-spec.md#44-compound-command-rules-from-morejs-and-deviceindexjs) |
| Powerful Cool / Powerful Heat (`6F01`) | `X2[0]=1`, `X2[1]=1`; capture `00` | One bit whose meaning depends on `RUN_MODE`; command sets Cool/Heat temperature and Auxiliary Heat as appropriate and clears competing presets | **Likely `boost` preset.** Useful. Verify that excluded presets clear in `A1` and how a normal mode change exits boost. |
| Sleep (`6D01`) | `X2[2]=1`; capture `00` | Compound command sets quiet fan, illumination and clears Powerful/Moist Cool; UI refuses it while AC is off | **Known command; useful preset.** Requires interaction testing. |
| Second Sleep UI entry | `X2[3]=0` on `CS-Y18KT10N` (`X2=11100100`) | `more.js` gates `codeShow8` on `X2[3] != "0"` (hidden on this unit). Even when `X2[3]=1`, `dataInit` mirrors `6D01` to both `code7` and `code8`, and `click` runs one shared `7 == c || 8 == c` branch producing identical outgoing frames (`6D01=01/00` plus the same compound clears). No other capability bit or model branch distinguishes them. | **Resolved (#25): duplicate UI alias, not distinct state.** Keep one stable `sleep` preset (`6D01`) gated on `X2[2] == 1 or X2[3] == 1`. |
| Internal Self-Clean (`1201`) | `X2[4]=0` selects Self-Clean semantics; `X2[5]=1`; capture `000000` | Property-only start/stop and exclusive special page | **Known command/UI; active behavior unknown.** See §1. |
| Away Dehumidification (`C001`) | `X2[7]=0`; capture nevertheless contains `00` | Separate Dry operation when advertised | **Unsupported for this capability.** Do not expose merely because `A1` contains a zero-valued EPC. |
| Panel illumination (`C101`) | `X3[2]=1`; capture `00` | Inverse: public ON/lit = raw `00`; public OFF/dim = raw `01` | **Known and low-risk switch candidate.** Physical panel observation established the inverse polarity; public semantics are inverted only at the protocol boundary while raw `C101` remains lossless. |
| Sterilization (`6B01`) | `X3[4]=1`; capture `00` | Direct start `01`; special-page source is incomplete | **Needs-info candidate.** See §1. |
| Auxiliary Heat (`6C01`) | `X3[5]=1`; capture `01` in Heat | Mini-app rejects control unless `RUN_MODE=HEAT` | **Known gating and observed active state.** Good switch, disabled outside Heat. |
| Timers | `X3[6:8] = "10"`; capture `C801=C901=000168` | `C601` daily on time, `C701` daily off time, `C801` relative on timer, `C901` relative off timer, `C501` current clock; values use enable byte + hex minutes | **Known source semantics; useful but complex.** Candidate for a later ticket, with live A1 round-trip on one schedule type. `timing/timing.js:2` and `timingSetUp/timingSetUp.js:2` show the encodings. |
| Fault status/code / run-forbidden | Capture: `8800=42`, `8400=0000`, `runForbidden=0` | App blocks some actions when `runForbidden==1` (`deviceIndex.js:2`, `cannotRun`) | **Known and useful diagnostics.** Candidate binary problem sensor plus fault-code sensor; do not treat the code as a normal climate condition. |
| 6-byte model capability metadata (`7F01`) | Observed `CS-24` plus `00 53 E4 2E 00 00` | Parsed as diagnostic/model metadata | **Known raw inventory.** Preserve unknown trailing bytes; not a user-control candidate. |

### 3.2 Features explicitly absent for this capability

The capability bits say these are not advertised on the current model:

- fresh air / ERV (`X1[2] == 00`), including `1E01`, `1F01`, and standalone fresh air;
- alternate LED `1401` (`X3[0]=0`);
- Oxygen generation `CC01` (`X3[1]=0`);
- voice prompts `6501` (`X3[3]=0`);
- UVC `CF01`, Long Distance `7901`, AI Sleep `7501`, and Scene Dehumidify `7B01` (`X4=0`); and
- Away Dehumidification `C001` (`X2[7]=0`).

Their source mappings remain useful for future models but are not planning commitments for this unit. In particular, zero-valued EPCs in an `A1` frame are not enough to override a capability bit.

### 3.3 Features not safely exposable yet

- **Indoor temperature:** not present in the documented captures. Use no `current_temperature` unless an external HA sensor is configured. See [`docs/panasonic-ble-ha-spec.md:7-18`](../panasonic-ble-ha-spec.md#key-characteristics).
- **Humidity:** the mini-app supports `7A01`, but this capability/capture does not contain it. Expose only if a future `A1` actually reports it and it is not `0xFF` ([`docs/panasonic-ble-ha-spec.md:203-215`](../panasonic-ble-ha-spec.md#43-diagnostic-sensor-and-timer-properties)).
- **Sterilization as a normal toggle:** the app has no reliable off path. Hold this feature for hardware verification rather than exposing a switch.
- **Control-accepted guarantees:** no active-write captures exist for these remaining features; exact `A1` side effects remain open even where the outgoing command is exact.

## 4. Suggested needs-info tickets

1. **Self-Clean active-state capture.** Collect consecutive `A1` before start, after `1201=000001`, and after automatic/manual completion. Record `8000`, `B000`, fan/vane values, duration, cancellation, and physical unit behavior.
2. **Sterilization lifecycle.** Determine whether `6B01=01` is finite or latched, whether `00` cancels it, what `8000`/`B000` become, and whether the physical/unit UI locks normal controls. The mini-app index-14 flow is internally inconsistent.
3. **Standalone nanoeX round trip (verified on Game Room unit, issue #23).** Transition `OFF -> standalone ON -> standalone OFF` confirmed `(30,45,2000,01)` -> `(31,45,2000,01)`, latch persistence across BLE reconnect, physical on/off behavior, and byte-for-byte equivalence with ordinary `8000=31` power-off.
4. **Timer round trip.** Choose one relative timer and one daily schedule; verify `C5xx` byte order, current-clock requirement, enabled-bit placement, persistence, and resulting `A1` values. The mini-app timing code supports this, but no live schedule capture is present.
5. **Second Sleep meaning (resolved, issue #25).** `CS-Y18KT10N` (`0,83,228,46,0,0`, `X2=11100100`) has `X2[2]=1` and `X2[3]=0`, so `codeShow8` is unavailable on this model. Across all unpacked mini-app modules, no capability bit (`X0..X5`), model branch, or EPC differentiates entries 7 and 8: both read `6D01`, both execute the single `7 == c || 8 == c` handler (`A0 24 09 6D01 01 01 6F01 01 00 6E01 01 00 A000 01 31 8000 01 30 C101 01 01 7901 01 00 7501 01 00 D000 01 41` to enable, `A0 0C 03 6D01 01 00 8000 01 30 D000 01 41` to disable), and the only separate sleep protocol feature is `AI Sleep` (`X4[3]`, `7501`/`7601`, absent here). One stable `sleep` preset (`6D01`) is sufficient.
6. **Preset conflict matrix.** Verify active/readback behavior when Powerful, Moist Cool, Sleep, Auxiliary Heat, and scene-like states are combined or changed. The mini-app has explicit compound clears, but hardware precedence is not captured.

## Home Assistant state-exposure decision

For fan and vane state, standard climate attributes are the useful automation surface: automations can inspect `fan_mode`, `swing_mode`, and `swing_horizontal_mode` directly on the climate entity. Preset state is similarly exposed as `preset_mode`. For example, an automation that cares whether the AC is cooling can inspect the climate entity's `state == "cool"`, while the front-door automation can separately inspect the door entity; no mirrored state sensor is needed.

Independent feature state, diagnostics, and operations use separate entities only when they are not standard climate concepts: nanoeX and other feature switches, the Internal Self-Clean operation, the problem binary sensor, and fault-code/humidity sensors. This keeps climate controls native while retaining readable entities for state-based automations.

## nanoeX switch-state semantics

During normal HVAC operation, a nanoeX switch reads `RUN_STATUS == ON` and `NANOE == 0x2000`, regardless of `RUN_MODE`. During standalone operation it additionally reads `ALONE_NANOE == 0x01` and `RUN_MODE == FAN_ONLY`; a standalone-off confirmation can preserve `NANOE == 0x2000` and `ALONE_NANOE == 0x01` while `RUN_STATUS == OFF`.

If the switch read raw `NANOE == 0x2000`, an air conditioner switched off from standalone nanoeX would incorrectly show the switch as on even though the operation is no longer running. Therefore the public switch state is **active nanoeX operation**, while the latent firmware latch remains internal protocol state. This also means toggling the switch off in standalone operation controls the same `RUN_STATUS` used by the climate entity, so the climate entity becomes `off` after confirmation.

## Product decisions for the remaining feature plan

- Fan controls use `auto`, `quiet`, `low`, `medium`, `high`, and `turbo`; the intermediate source values normalize to the nearest public mode.
- Vane controls use descriptive fixed, swing, auto, and stop positions.
- Presets use `boost`, `sleep`, and `moist_cool`; Home Assistant displays `moist_cool` as **Comfort Cool**.
- Preset changes clear mutually incompatible preset fields. Selecting `none` clears the active preset while retaining ordinary climate mode and target temperature.
- Raw/decoded protocol diagnostics are available only when a per-entry developer logging option is enabled. In that mode, the integration exposes the latest known/unknown `A1` properties through HA diagnostics and logs newly observed EPC/value combinations. It creates no speculative entities.
- nanoeX is an active-operation switch. Standalone nanoeX is represented as the climate entity in fan-only mode, not as a separate purifier device.
- Auxiliary Heat is available only in Heat mode. Panel illumination is writable independently of HVAC power.
- Active Internal Self-Clean rejects ordinary mode, temperature, and fan changes. Its own control behavior and vane behavior remain blocked pending hardware verification.
- Sterilization remains unexposed until its lifecycle and cancellation semantics are hardware-verified.
- Humidity and other unsupported measurements are not created speculatively.
- Fan writes while off remain a hardware decision. If both outcomes are possible, a per-entry option will decide whether fan selection preserves off state or turns the air conditioner on.
- Boost is valid only while the confirmed climate entity is actively in Cool or Heat. Powerful Fan/Dry/Off transitions are rejected rather than guessed from the last stored mode.
- The per-entry developer diagnostics option defaults off and exposes only the latest decoded/raw snapshot plus novel EPC/value debug observations. The protocol content has no tokens or cloud credentials, but DevID, MAC/BLE address, model, and raw state are identifying device data; omit transport/deployment values and redact identifiers in shared reports when appropriate.
- Avoid temporary read-only entities that would later be paired with writable controls. A feature with no verified write stays in protocol diagnostics only; once its write lifecycle is verified, it is introduced once in its final Home Assistant domain. This avoids entity sprawl while keeping entity IDs and automations stable.
- Where a useful read entity already exists independently of a later control, preserve that entity and add only the genuinely distinct control entity; never repurpose one entity domain into another.
- Ordinary unsupported capabilities create no entity unless developer diagnostics exposes their raw values.
- Auxiliary Heat is commandable only in confirmed Heat mode, and the switch is unavailable outside Heat.
- Active Internal Self-Clean rejects ordinary climate off/mode/temperature/fan control until its dedicated reversible behavior is proven.
- Entity option lists are derived from capability bits; unsupported values are omitted.
- Fan and vane changes use the existing 250 ms per-unit intent/coalescing path, so closely related fields can become one compound command.
- Missing preset EPCs retain the last confirmed bit rather than being treated as off; raw diagnostics records omissions. If multiple preset bits are active, public state uses `sleep` → `moist_cool` → `boost` while all raw bits remain visible in protocol diagnostics.
- Feature commands use the shared coordinator and transaction serializer.
- nanoeX remains attached through normal presets; selecting a normal mode or preset exits standalone nanoeX behavior.
- Every writable feature remains experimental until the designated Game Room unit completes a human-confirmed read/write/readback check.

## Bottom line

The outgoing wire format for all three requested special operations is now specific enough to encode. The main planning uncertainties are not command bytes but **resulting peripheral state, completion/cancellation, and control exclusivity**. Those should stay in `needs-info`/hardware-verification tickets rather than be converted into assumed `RUN_STATUS` or `RUN_MODE` transitions.
