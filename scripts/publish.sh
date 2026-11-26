#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

REPO_NAME="${REPO_NAME:-pzzzzz}"
RELEASE_TAG="${RELEASE_TAG:-arch-repo}"

cd "$(dirname "$0")/.."

if ! gh release view "$RELEASE_TAG" >/dev/null 2>&1; then
    gh release create "$RELEASE_TAG" --target "$GITHUB_SHA" \
        --title 'Arch Linux repository (x86_64)' \
        --notes 'Personal Arch Linux binary repository built and verified via GitHub Actions. See the repository README for pacman/yay setup.'
fi

existing_assets=$(gh release view "$RELEASE_TAG" --json assets --jq '.assets[].name')

# Upload newly built packages first, retaining any previously published bytes
# under the exact same version so published packages are never silently mutated.
built_packages=(out/*.pkg.tar.zst)
if ((${#built_packages[@]} == 0)); then
    echo 'No built packages found in out/' >&2
    exit 1
fi

for package in "${built_packages[@]}"; do
    name=$(basename "$package")
    if printf '%s\n' "$existing_assets" | grep -Fxq "$name"; then
        tmp_dir=$(mktemp -d)
        gh release download "$RELEASE_TAG" --pattern "$name" --dir "$tmp_dir"
        cp "$tmp_dir/$name" "$package"
        rm -rf "$tmp_dir"
    else
        gh release upload "$RELEASE_TAG" "$package"
    fi
done

# Assemble the current active package set across ALL packages/* so incremental
# single-package updates never drop other packages from the pacman database.
repo_stage=$(mktemp -d)
trap 'rm -rf "$repo_stage"' EXIT

for srcinfo in packages/*/.SRCINFO; do
    pkg_file=$(awk '
        $1 == "pkgname" && !name { name = $3 }
        $1 == "pkgver"  && !ver  { ver  = $3 }
        $1 == "pkgrel"  && !rel  { rel  = $3 }
        $1 == "arch"    && !arch { arch = $3 }
        END { printf "%s-%s-%s-%s.pkg.tar.zst", name, ver, rel, arch }
    ' "$srcinfo")

    if [[ -f "out/$pkg_file" ]]; then
        cp "out/$pkg_file" "$repo_stage/$pkg_file"
    else
        gh release download "$RELEASE_TAG" --pattern "$pkg_file" --dir "$repo_stage"
    fi
done

docker run --rm \
    -e "REPO_NAME=$REPO_NAME" \
    -v "$repo_stage:/repo" \
    -w /repo \
    archlinux:base-devel \
    bash -c '
        set -euo pipefail
        rm -f "${REPO_NAME}.db"* "${REPO_NAME}.files"*
        repo-add "${REPO_NAME}.db.tar.gz" ./*.pkg.tar.zst
        cp --remove-destination "${REPO_NAME}.db.tar.gz" "${REPO_NAME}.db"
        cp --remove-destination "${REPO_NAME}.files.tar.gz" "${REPO_NAME}.files"
        sha256sum ./*.pkg.tar.zst > SHA256SUMS
    '

# Upload repository database last so clients never see references to missing packages.
gh release upload "$RELEASE_TAG" \
    "$repo_stage/SHA256SUMS" \
    "$repo_stage/${REPO_NAME}.files" \
    "$repo_stage/${REPO_NAME}.files.tar.gz" \
    "$repo_stage/${REPO_NAME}.db.tar.gz" \
    "$repo_stage/${REPO_NAME}.db" \
    --clobber

# Completion markers are written only after the database is fully published.
for package in "${built_packages[@]}"; do
    sha256sum "$package" > "$package.ready"
    gh release upload "$RELEASE_TAG" "$package.ready" --clobber
done
