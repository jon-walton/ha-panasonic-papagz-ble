## Agent skills

### Issue tracker

Issues for this repo are tracked in GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default five-label triage vocabulary. See `docs/agents/triage-labels.md`.

### Domain docs

Read `CONTEXT.md` and relevant `docs/adr/` entries before exploring. See `docs/agents/domain.md`.

### Verification & deployment

Run `./scripts/check` before committing or reporting completion. Deploy updates with `scripts/deploy-to-home-assistant.sh` (restarts Home Assistant unless `--no-restart` is passed) and inspect live integration logs read-only with `scripts/ha-logs.sh`.

### Protocol evidence and review standards

For PAPAGZ framing, captures, capabilities, EPC mappings, and golden bytes, start with `docs/panasonic-ble-ha-spec.md` and the sanitized `docs/papagz-protocol-reference.md`. Review changes against `CODING_STANDARDS.md`.

### Documentation

- Document current behavior, verified protocol facts, and open questions. Do not add historical commentary (dates, issue or ticket numbers, superseded hypotheses, or "initial release" / "previously" framing) unless needed to explain a non-obvious constraint.
- Never reference personal locations, room names, physical setup details, personal host hardware, or machine-specific paths.
