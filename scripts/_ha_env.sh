#!/usr/bin/env bash
# Shared local environment loading and validation for Home Assistant scripts.

load_ha_env() {
    local repository="$1"
    local env_file="${PAPAGZ_DEPLOY_ENV_FILE:-${repository}/.env}"

    fail() {
        printf '%s: %s\n' "${HA_SCRIPT_ACTION:-command failed}" "$*" >&2
        exit 1
    }

    if [[ ! -f "$env_file" ]]; then
        fail "PAPAGZ deployment environment file is missing: $env_file (copy .env.example to .env)"
    fi

    # Do not allow a shell environment or a caller's exported variables to supply a
    # host, user, or config path that is absent from the explicit local config file.
    unset HA_HOST HA_USER HA_CONFIG_DIR
    # shellcheck disable=SC1090
    source "$env_file"

    if [[ -z "${HA_HOST:-}" ]]; then
        fail "HA_HOST is required in the local deployment environment"
    fi
    if [[ -z "${HA_USER:-}" ]]; then
        fail "HA_USER is required in the local deployment environment"
    fi
    if [[ -z "${HA_CONFIG_DIR:-}" ]]; then
        fail "HA_CONFIG_DIR is required in the local deployment environment"
    fi

    while [[ "$HA_CONFIG_DIR" == */ && "$HA_CONFIG_DIR" != "/" ]]; do
        HA_CONFIG_DIR="${HA_CONFIG_DIR%/}"
    done

    if [[ ! "$HA_HOST" =~ ^[A-Za-z0-9._:-]+$ ]]; then
        fail "HA_HOST is unsafe: $HA_HOST"
    fi
    if [[ ! "$HA_USER" =~ ^[A-Za-z0-9._-]+$ ]]; then
        fail "HA_USER is unsafe: $HA_USER"
    fi
    if [[ ! "$HA_CONFIG_DIR" =~ ^/[A-Za-z0-9/._+-]+$ || "$HA_CONFIG_DIR" == "/" ]]; then
        fail "HA_CONFIG_DIR is unsafe: $HA_CONFIG_DIR"
    fi

    REMOTE="${HA_USER}@${HA_HOST}"
    SSH_OPTIONS=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
}
