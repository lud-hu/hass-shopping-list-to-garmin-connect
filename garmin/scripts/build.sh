#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
compiler=${MONKEYC:-monkeyc}
if [ -n "${CIQ_SDK_HOME:-}" ]; then compiler="$CIQ_SDK_HOME/bin/monkeyc"; fi
if ! command -v "$compiler" >/dev/null 2>&1; then
    printf '%s\n' 'Set CIQ_SDK_HOME to an installed SDK, or MONKEYC to its compiler.' >&2
    exit 1
fi
if [ -z "${DEVELOPER_KEY:-}" ] || [ ! -f "$DEVELOPER_KEY" ]; then
    printf '%s\n' 'Set DEVELOPER_KEY to your private DER signing key (never commit it).' >&2
    exit 1
fi
jungle=monkey.jungle
device=${CIQ_DEVICE:-fr965}
output=bin/ShoppingList.prg
if [ "${PRIVATE_BUILD:-0}" = 1 ]; then
    umask 077
    output=private/bin/ShoppingList-private.prg
    jungle=private/provisioned.jungle
    if [ ! -f "$jungle" ]; then
        printf '%s\n' 'Run python3 scripts/provision.py first.' >&2
        exit 1
    fi
fi
mkdir -p "${output%/*}"
if [ "${TEST_BUILD:-0}" = 1 ]; then
    if [ "${PRIVATE_BUILD:-0}" = 1 ]; then
        printf '%s\n' 'Test builds use fake credentials; do not combine TEST_BUILD and PRIVATE_BUILD.' >&2
        exit 1
    fi
    jungle=tests.jungle
    exec "$compiler" -f "$jungle" -d "$device" -y "$DEVELOPER_KEY" -o bin/ShoppingList-test.prg -t -w
fi
exec "$compiler" -f "$jungle" -d "$device" -y "$DEVELOPER_KEY" -o "$output" -w
