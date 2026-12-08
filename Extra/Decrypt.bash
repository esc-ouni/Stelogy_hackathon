#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s [--prod]\n' "$0"
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    usage
    printf 'Decrypts .env.enc to .env in Extra/ (default) or Extra/production/ (--prod).\n'
    printf 'Set ENV_PASSPHRASE or enter it when prompted.\n'
    exit 0
fi

config_dir=Extra
if [[ $# == 1 && $1 == --prod ]]; then
    config_dir=Extra/production
elif (( $# != 0 )); then
    usage >&2
    exit 2
fi

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
input="$repo_root/$config_dir/.env.enc"
output="$repo_root/$config_dir/.env"

if [[ ! -f "$input" || -d "$output" ]]; then
    printf 'Expected a file at %s/.env.enc and a file destination at %s/.env.\n' "$config_dir" "$config_dir" >&2
    exit 1
fi

passphrase="${ENV_PASSPHRASE:-}"
if [[ -z "$passphrase" && -t 0 ]]; then
    read -rsp 'Decryption passphrase: ' passphrase
    printf '\n' >&2
fi
if [[ -z "$passphrase" ]]; then
    printf 'Supply a nonempty ENV_PASSPHRASE or run the script interactively.\n' >&2
    exit 1
fi
unset ENV_PASSPHRASE

umask 077
temp_file="$(mktemp "$repo_root/$config_dir/.env-tmp.XXXXXXXX")"
trap 'rm -f -- "$temp_file"' EXIT
if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -md sha256 \
    -in "$input" -out "$temp_file" -pass fd:3 3<<<"$passphrase"; then
    printf 'Decryption failed. Check the passphrase and encrypted file.\n' >&2
    exit 1
fi
mv -f -- "$temp_file" "$output"
printf 'Decrypted %s/.env.enc into %s/.env.\n' "$config_dir" "$config_dir"
