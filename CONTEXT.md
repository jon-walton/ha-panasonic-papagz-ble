# Panasonic PAPAGZ BLE

This context covers local Home Assistant control of mainland-China Panasonic air conditioners through the BLE protocol used by the PAPAGZ WeChat mini program.

## Language

**Air conditioner**:
An indoor wall unit controlled over the PAPAGZ BLE protocol. `CS-Y18KT10N` is the primary hardware-verified model, while other models may expose overlapping or different capabilities.
_Avoid_: device, AC, endpoint

**DevID**:
The air conditioner's stable protocol identity, containing its hardware MAC, category, and model. A DevID is obtained by connecting to the air conditioner and receiving its identity indication; it is not taken from the advertisement or from the host operating system's Bluetooth address format.
_Avoid_: BLE address, local name

**BLE address**:
The transport locator Home Assistant uses to reconnect to an air conditioner through its current Bluetooth environment. It is distinct from the DevID and may be platform-specific.
_Avoid_: device identity, unique ID

**BLE capability set**:
The six-integer value returned by the unit that declares supported controls and their model-specific encoding. Entity availability must be derived from this set rather than assumed from the air-conditioner model name alone.
_Avoid_: feature mask, model capabilities

**Confirmed state**:
The air-conditioner state decoded from an `0xA1` indication returned by the unit. Home Assistant presents this state rather than optimistically presenting a requested command as completed state.
_Avoid_: optimistic state, requested state

**Climate preset**:
A mutually exclusive comfort behavior layered over a normal HVAC mode, such as Powerful, Sleep, or Moist Cool. A preset does not have a separate physical identity or connection.
_Avoid_: scene, mode switch, operating mode

**Special operation**:
A firmware operation such as Internal Self-Clean or Sterilization whose state is represented by a dedicated EPC. It can temporarily shape or replace normal HVAC interaction, but its effect on normal controls must be based on observed confirmed state rather than assumed from the command alone.
_Avoid_: preset, maintenance mode

**Feature state entity**:
A read/write Home Assistant entity for an independent PAPAGZ feature, such as nanoeX, panel illumination, or Auxiliary Heat. Its state is derived from the relevant confirmed-state properties and its command shares the air conditioner's serialized command transaction.
_Avoid_: climate attribute, thermostat mode

**Command transaction**:
A serialized BLE session that connects, subscribes, obtains state, optionally writes one command frame, waits for readback, and disconnects.
_Avoid_: persistent connection, poll request

**Custom integration**:
The HACS-compatible integration installed in Home Assistant's `config/custom_components` directory. It is not intended to target Home Assistant Core during the initial development phase.
_Avoid_: core integration, add-on, app
