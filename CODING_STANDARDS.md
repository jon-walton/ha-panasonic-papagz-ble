# Coding standards

## Protocol command evidence

- Assert complete outgoing protocol frames as exact bytes, not selected properties or parser output. Cover every supported public command variant, including beep-enabled and beep-disabled forms where applicable.
- Golden fixtures must cover malformed lengths/truncation and representative diagnostic encodings, including ASCII H/F error-code payloads.
- Every automated command-path test must use the fake GATT boundary. A test must never discover, connect to, or write to a physical air conditioner.

## Transport & error reporting

- Client transport and confirmation errors must identify the failing GATT phase (`connect`, `start_notify`, `0xB008 read`, `write`, `0xB008 readback`) and exact unmatched or missing fields rather than collapsing distinct failure modes into one generic message.

## Hardware validation

- Physical writes belong only in the explicitly guarded `papagz-probe` workflow. They must recheck DevID, original power, and original target temperature before writing, and must never be invoked from tests, deployment, `scripts/check`, or routine smoke automation.
- Treat matching A1 state as protocol confirmation only. A hardware test additionally requires a human observation of the physical display and, when expected, the audible beep. On disagreement, stop and diagnose without replay or restoration automation.
