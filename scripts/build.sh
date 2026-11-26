#!/usr/bin/env bash
# Run as root inside archlinux:base-devel, with the checkout mounted at /work.
# Optional arguments specify package directory names under packages/.
set -euo pipefail
shopt -s nullglob

REPO_NAME="${REPO_NAME:-pzzzzz}"

cd /work
pacman-key --init
pacman-key --populate archlinux
pacman -Syu --noconfirm --needed git python sudo

id builder &>/dev/null || useradd -m builder
printf 'builder ALL=(ALL) NOPASSWD: /usr/bin/pacman\n' > /etc/sudoers.d/builder

if (($# > 0)); then
    targets=("$@")
else
    targets=()
    for pkgbuild in packages/*/PKGBUILD; do
        targets+=("$(basename "$(dirname "$pkgbuild")")")
    done
fi

if ((${#targets[@]} == 0)); then
    echo 'No packages found under packages/' >&2
    exit 1
fi

rm -rf /work/out
mkdir -p /work/out/metadata

built_names=()
for pkg in "${targets[@]}"; do
    pkg_dir="/work/packages/$pkg"
    if [[ ! -f "$pkg_dir/PKGBUILD" ]]; then
        echo "Missing PKGBUILD for package: $pkg" >&2
        exit 1
    fi

    echo "==> Building package: $pkg"
    build_dir="/build/$pkg"
    rm -rf "$build_dir"
    install -d -o builder -g builder "$build_dir"

    # Copy PKGBUILD and any companion packaging files (e.g. patches, services).
    for item in "$pkg_dir"/*; do
        base=$(basename "$item")
        case "$base" in
            .SRCINFO|package.json|upstream.json|verify.sh) continue ;;
            *) cp -r "$item" "$build_dir/" ;;
        esac
    done

    if [[ -d "/work/.cache/$pkg" ]]; then
        cp -n "/work/.cache/$pkg"/* "$build_dir/" 2>/dev/null || true
    fi

    chown -R builder:builder "$build_dir"
    pushd "$build_dir" >/dev/null
    runuser -u builder -- makepkg --syncdeps --noconfirm --cleanbuild
    runuser -u builder -- makepkg --printsrcinfo > "$pkg_dir/.SRCINFO"
    mapfile -t packages < <(runuser -u builder -- makepkg --packagelist)
    cp "${packages[@]}" /work/out/
    for file in "${packages[@]}"; do
        built_names+=("$(basename "$file")")
    done
    popd >/dev/null

    mkdir -p "/work/out/metadata/$pkg"
    cp "$pkg_dir/PKGBUILD" "$pkg_dir/.SRCINFO" "/work/out/metadata/$pkg/"
    if [[ -f "$pkg_dir/upstream.json" ]]; then
        cp "$pkg_dir/upstream.json" "/work/out/metadata/$pkg/"
    fi
done

cd /work/out
repo-add "${REPO_NAME}.db.tar.gz" "${built_names[@]}"
# Release assets must be real files, not repo-add symlinks.
cp --remove-destination "${REPO_NAME}.db.tar.gz" "${REPO_NAME}.db"
cp --remove-destination "${REPO_NAME}.files.tar.gz" "${REPO_NAME}.files"
sha256sum "${built_names[@]}" > SHA256SUMS

host_owner=$(stat -c '%u:%g' /work/packages)
chown -R "$host_owner" /work/out /work/packages/*/.SRCINFO
