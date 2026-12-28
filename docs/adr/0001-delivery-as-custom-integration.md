# Deliver as a custom integration, with native Home Assistant Bluetooth

The Panasonic PAPAGZ BLE integration will initially ship as a HACS-compatible custom integration rather than targeting Home Assistant Core. This permits fast local iteration, hardware-sensitive releases, and direct deployment into `config/custom_components` without waiting for Core review or GitHub CI.

The integration will use Home Assistant's native Bluetooth APIs rather than MQTT. The SLZB-06 is a Zigbee coordinator, and introducing a separate BLE-to-MQTT bridge would add another protocol, state owner, and failure domain without solving the device-control problem.

The first verified target is `CS-Y18KT10N`; protocol decoding remains capability-driven so support may expand after hardware verification. Commanded values are not treated as confirmed state until an updated `0xA1` indication is received.
