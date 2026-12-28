# Panasonic PAPAGZ BLE

This context covers local Home Assistant control of mainland-China Panasonic air conditioners through the BLE protocol used by the PAPAGZ WeChat mini program.

## Language

**Air conditioner**:
An indoor wall unit controlled over the PAPAGZ BLE protocol. `CS-Y18KT10N` is the initially verified model, while other models may expose overlapping or different capabilities.
_Avoid_: device, AC, endpoint

**BLE capability set**:
The six-integer value returned by the unit that declares supported controls and their model-specific encoding. Entity availability must be derived from this set rather than assumed from the air-conditioner model name alone.
_Avoid_: feature mask, model capabilities

**Confirmed state**:
The air-conditioner state decoded from an `0xA1` indication returned by the unit. Home Assistant presents this state rather than optimistically presenting a requested command as completed state.
_Avoid_: optimistic state, requested state

**Command transaction**:
A serialized BLE session that connects, subscribes, obtains state, optionally writes one command frame, waits for readback, and disconnects.
_Avoid_: persistent connection, poll request

**Custom integration**:
The HACS-compatible integration installed in Home Assistant's `config/custom_components` directory. It is not intended to target Home Assistant Core during the initial development phase.
_Avoid_: core integration, add-on, app
