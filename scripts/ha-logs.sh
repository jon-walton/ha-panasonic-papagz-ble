#!/usr/bin/env bash
# Read-only helper to inspect Home Assistant PAPAGZ/BLE logs and deployed freshness.
set -euo pipefail

REPOSITORY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HA_SCRIPT_ACTION="ha-logs failed"
LINES=120

while [[ $# -gt 0 ]]; do
    case "$1" in
        --lines)
            LINES="${2:-}"
            shift 2
            ;;
        *)
            printf 'ha-logs failed: unknown argument: %s\n' "$1" >&2
            exit 1
            ;;
    esac
done

if [[ ! "$LINES" =~ ^[0-9]+$ || "$LINES" -le 0 ]]; then
    printf 'ha-logs failed: --lines must be a positive integer\n' >&2
    exit 1
fi

# shellcheck source=scripts/_ha_env.sh
source "${REPOSITORY}/scripts/_ha_env.sh"
load_ha_env "$REPOSITORY"

command -v ssh >/dev/null 2>&1 || fail "ssh is required"

DESTINATION_DIR="${HA_CONFIG_DIR}/custom_components/panasonic_papagz_ble"
ssh "${SSH_OPTIONS[@]}" "$REMOTE" "
    printf '=== Host clock ===\n'
    date
    printf '=== Latest deployed integration file ===\n'
    ls -lt '${DESTINATION_DIR}'/*.py 2>/dev/null | head -n 3 || true
    printf '=== Recent PAPAGZ / BLE / startup log lines ===\n'
    ha core logs -n '${LINES}' | grep -i -E 'papagz|not connected|bleak|a1|b008|unconfirmed|homeassistant\\.loader|error|warning' || true
"
