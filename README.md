# Panasonic PAPAGZ BLE for Home Assistant

Local Bluetooth Low Energy control of supported mainland-China Panasonic air conditioners exposed by the `松下空调智控` PAPAGZ protocol.

This repository is for a HACS-compatible Home Assistant custom integration, with the `CS-Y18KT10N` as the initially verified target.

## Status

Design and hardware validation are in progress. The protocol and planning baseline are documented in the external source notes and will be folded into build tickets after the design is settled.

## Development

The integration will live under `custom_components/panasonic_papagz_ble` so it can be installed into Home Assistant's `config/custom_components` directory without GitHub CI or a release process.
