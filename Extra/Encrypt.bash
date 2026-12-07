#!/usr/bin/env bash
set -euo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    printf 'Usage: %s\nEncrypts Extra/.env to Extra/.env.enc. Set ENV_PASSPHRASE or enter it when prompted.\n' "$0"
    exit 0
fi
if (( $# != 0 )); then
    printf 'Usage: %s\n' "$0" >&2
    exit 2
fi

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
input="$repo_root/Extra/.env"
output="$repo_root/Extra/.env.enc"

if [[ ! -f "$input" || -d "$output" ]]; then
    printf 'Expected a file at Extra/.env and a file destination at Extra/.env.enc.\n' >&2
    exit 1
fi

passphrase="${ENV_PASSPHRASE:-}"
if [[ -z "$passphrase" && -t 0 ]]; then
    read -rsp 'Encryption passphrase: ' passphrase
    printf '\n' >&2
    read -rsp 'Confirm passphrase: ' confirmation
    printf '\n' >&2
    if [[ "$passphrase" != "$confirmation" ]]; then
        printf 'Passphrases do not match.\n' >&2
        exit 1
    fi
fi
if [[ -z "$passphrase" ]]; then
    printf 'Supply a nonempty ENV_PASSPHRASE or run the script interactively.\n' >&2
    exit 1
fi
unset ENV_PASSPHRASE

umask 077
temp_file="$(mktemp "$repo_root/Extra/.env-tmp.XXXXXXXX")"
trap 'rm -f -- "$temp_file"' EXIT
openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -md sha256 \
    -in "$input" -out "$temp_file" -pass fd:3 3<<<"$passphrase"
mv -f -- "$temp_file" "$output"
printf 'Encrypted Extra/.env into Extra/.env.enc.\n'
