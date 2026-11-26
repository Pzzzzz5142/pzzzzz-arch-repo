#!/usr/bin/env bash
set -euo pipefail

expected_version=$(awk '$1 == "pkgver" {v=$3} END {print v}' /work/packages/antigravity-cli/.SRCINFO)
test -x /usr/bin/agy

version_output=$(agy --version)
printf '%s\n' "$version_output"
test "$version_output" = "$expected_version"

agy --help >/dev/null

ldd_output=$(ldd /usr/bin/agy 2>&1 || true)
printf '%s\n' "$ldd_output"
if [[ "$ldd_output" == *'not found'* ]]; then
    exit 1
fi
