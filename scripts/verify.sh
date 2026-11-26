#!/usr/bin/env bash
# A separate clean Arch container installs built packages through the local repository.
# Optional arguments specify package directory names under packages/.
set -euo pipefail
shopt -s nullglob

REPO_NAME="${REPO_NAME:-pzzzzz}"

# The Docker image omits documentation by default; verify complete packages.
sed -i '/^NoExtract[[:space:]]*=/d' /etc/pacman.conf
pacman-key --init
pacman-key --populate archlinux
pacman -Syu --noconfirm

cat >> /etc/pacman.conf <<CONFIG

[${REPO_NAME}]
SigLevel = Optional
Server = file:///work/out
CONFIG

if (($# > 0)); then
    targets=("$@")
else
    targets=()
    for meta_dir in /work/out/metadata/*; do
        if [[ -d "$meta_dir" ]]; then
            targets+=("$(basename "$meta_dir")")
        fi
    done
fi

if ((${#targets[@]} == 0)); then
    echo 'No built packages to verify in /work/out/metadata' >&2
    exit 1
fi

for pkg in "${targets[@]}"; do
    srcinfo="/work/packages/$pkg/.SRCINFO"
    pkgname=$(awk '$1 == "pkgname" {print $3; exit}' "$srcinfo")
    expected_version=$(awk '$1 == "pkgver" {v=$3} $1 == "pkgrel" {r=$3} END {print v "-" r}' "$srcinfo")

    echo "==> Verifying package: $pkgname ($expected_version)"
    pacman -Syu --noconfirm "$pkgname"

    installed_version=$(pacman -Q "$pkgname" | cut -d ' ' -f2)
    test "$installed_version" = "$expected_version"
    pacman -Qkk "$pkgname"

    if [[ -f "/work/packages/$pkg/verify.sh" ]]; then
        bash "/work/packages/$pkg/verify.sh"
    fi
done
