# Extend the air conditioner's native entity model

Remaining PAPAGZ features will use Home Assistant's standard climate state and attributes for HVAC state, fan, vanes, and presets. Independent writable features will be capability-gated entities attached to the existing air-conditioner device; diagnostics will use diagnostic entities or opt-in protocol diagnostics rather than mirrored template sensors.

A feature without a verified write lifecycle is not given a temporary read entity and later a second writable entity. It remains visible only in protocol diagnostics until it can be introduced once in its final domain with a stable unique ID. This avoids entity sprawl without forcing later automation/dashboard migrations.

All feature commands continue through the per-air-conditioner coordinator and command serializer, so mode, preset, fan, vane, and feature changes can be coalesced into one confirmed transaction. Public state is derived only from confirmed `A1` indications; raw conflicts and omissions are retained for opt-in protocol diagnostics.
