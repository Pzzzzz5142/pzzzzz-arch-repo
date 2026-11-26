#!/usr/bin/env bash
set -euo pipefail

expected_version=$(awk '$1 == "pkgver" {v=$3} END {print v}' /work/packages/herdr/.SRCINFO)
test -x /usr/bin/herdr

version_output=$(herdr --version)
printf '%s\n' "$version_output"
test "$version_output" = "herdr ${expected_version}"

herdr --help >/dev/null
herdr --default-config >/dev/null

ldd_output=$(ldd /usr/bin/herdr 2>&1 || true)
printf '%s\n' "$ldd_output"
if [[ "$ldd_output" == *'not found'* ]]; then
    exit 1
fi
