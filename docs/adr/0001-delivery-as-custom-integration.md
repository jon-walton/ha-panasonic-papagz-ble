# Deliver as a custom integration, with native Home Assistant Bluetooth

The Panasonic PAPAGZ BLE integration will initially ship as a HACS-compatible custom integration rather than targeting Home Assistant Core. This permits fast local iteration, hardware-sensitive releases, and direct deployment into `config/custom_components` without waiting for Core review or GitHub CI.

The integration will use Home Assistant's native Bluetooth APIs rather than MQTT. The SLZB-06 is a Zigbee coordinator, and introducing a separate BLE-to-MQTT bridge would add another protocol, state owner, and failure domain without solving the device-control problem.

The first verified target is `CS-Y18KT10N`; protocol decoding remains capability-driven so support may expand after hardware verification. Commanded values are not treated as confirmed state until an updated `0xA1` indication is received.

The `DevID` returned in the air conditioner's `0xB1` indication is the authoritative, stable identifier for a Home Assistant config entry. The platform-specific BLE address is transport-routing data and may be updated without replacing the entry.

Air conditioner commands are serialized per unit. A temperature or mode request while the air conditioner is off turns it on using the protocol's known-compatible compound write. Polling is fixed at 60 seconds while running and 300 seconds while off for the initial release.

The first release exposes no `current_temperature` value. Supported target temperatures are restricted to whole degrees for the initially verified `CS-Y18KT10N`; fan-only mode rejects temperature-only changes. Command failures are logged and distinguished between GATT failure and missing `0xA1` confirmation, without automatically repeating a write.

Beep behavior is configured independently for each air conditioner through its options. New air conditioners default to beeping on to match the vendor mini app. It is not a global integration setting.

A command transaction waits for matching `0xA1` confirmation before its Home Assistant service call completes. Commands are debounced for 250 ms; an already-running poll transaction finishes first and then executes the queued command. The timeout budget is 15 seconds for connection, 5 seconds for initial state, and 5 seconds for post-command confirmation. A GATT write is never repeated automatically.
