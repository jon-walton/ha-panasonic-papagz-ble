# Panasonic PAPAGZ BLE for Home Assistant

Local Bluetooth Low Energy control of supported mainland-China Panasonic air conditioners exposed by the `松下空调智控` PAPAGZ protocol.

This repository is for a HACS-compatible Home Assistant custom integration, with the `CS-Y18KT10N` as the initially verified target.

## Status

The installable Home Assistant climate slice is implemented. PAPAGZ advertisements are matched through Home Assistant Bluetooth, a short GATT transaction obtains the stable DevID, capabilities, and initial confirmed state, and a climate entity exposes confirmed power, mode, and target temperature without a synthetic current room temperature. Power, HVAC-mode, and whole-degree temperature services send one beep-enabled compound `A0` frame and complete only after matching `A1` confirmation.

The sanitized protocol reference, exact captured golden frames, and command bytes remain documented in `docs/papagz-protocol-reference.md`. The optional probe is intentionally read-only: it discovers a PAPAGZ advertisement, connects, subscribes to `0xB007`, reads `0xB008`, prints identity/capabilities/confirmed state, and disconnects. It has no write option.

## Development

The integration lives under `custom_components/panasonic_papagz_ble` so it can be installed into Home Assistant's `config/custom_components` directory without GitHub CI or a release process.

Run the offline test suite with the standard library (no BLE dependency or hardware required):

```bash
python3 -m unittest discover -s tests -v
```

Install optional live-probe support and invoke the read-only probe separately:

```bash
python3 -m pip install -e '.[probe]'
papagz-probe
```

The protocol module imports no Home Assistant or Bleak modules. Automated integration tests use a fake GATT transport beneath the real client/protocol path; they never connect to Bluetooth hardware or write to an air conditioner. Command failures, invalid requests, and missing confirmation are surfaced through Home Assistant service errors without optimistic state or automatic write replay.
