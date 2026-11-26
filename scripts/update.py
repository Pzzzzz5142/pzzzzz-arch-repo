#!/usr/bin/env python3
"""Resolve and verify upstream releases for packages under packages/*/."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGES_DIR = ROOT / 'packages'

REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
VERSION_RE = re.compile(r'^[0-9]+(?:\.[0-9]+)+(?:[._+][A-Za-z0-9]+)*$')
HEX_RE_BY_ALGO = {
    'sha256': re.compile(r'^[a-f0-9]{64}$'),
    'sha512': re.compile(r'^[a-f0-9]{128}$'),
}
FILENAME_RE = re.compile(r'^[A-Za-z0-9._+-]+$')


def fetch(url: str, headers: dict[str, str] | None = None) -> bytes:
    if not url.startswith('https://'):
        raise ValueError(f'Refusing non-HTTPS URL: {url}')
    cmd = [
        'curl', '--fail', '--silent', '--show-error',
        '--location', '--retry', '3', '--max-time', '90',
    ]
    for key, value in (headers or {}).items():
        cmd.extend(['--header', f'{key}: {value}'])
    cmd.append(url)
    return subprocess.check_output(cmd)


def github_headers() -> dict[str, str]:
    headers = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'pzzzzz-arch-repo-updater',
    }
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def version_key(version: str) -> tuple[tuple[int, int | str], ...]:
    tokens = re.split(r'[._+]', version)
    result: list[tuple[int, int | str]] = []
    for token in tokens:
        if token.isdigit():
            result.append((0, int(token)))
        else:
            result.append((1, token))
    return tuple(result)


def get_nested(data: Any, path: list[str]) -> Any:
    current = data
    for key in path:
        if not isinstance(current, dict) or key not in current:
            raise ValueError(f'Missing field {path!r} in manifest')
        current = current[key]
    return current


def validate_url(url: Any, allowed_prefix: str) -> str:
    if not allowed_prefix.startswith('https://'):
        raise ValueError(f'allowed_url_prefix must be HTTPS: {allowed_prefix!r}')
    if (
        not isinstance(url, str)
        or not url.startswith(allowed_prefix)
        or any(ch.isspace() or ch == "'" for ch in url)
    ):
        raise ValueError(f'Unexpected download URL: {url!r}')
    return url


def validate_checksum(value: Any, algo: str) -> str:
    if algo not in HEX_RE_BY_ALGO:
        raise ValueError(f'Unsupported checksum algorithm: {algo!r}')
    if not isinstance(value, str) or not HEX_RE_BY_ALGO[algo].fullmatch(value.lower()):
        raise ValueError(f'Invalid {algo} digest: {value!r}')
    return value.lower()


def parse_checksum_file(text: str, asset_name: str, algo: str = 'sha256') -> str:
    expected_len = 64 if algo == 'sha256' else 128
    pattern = re.compile(rf'^([a-fA-F0-9]{{{expected_len}}})\s+\*?(\S+)$')
    matches: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        match = pattern.match(line)
        if not match:
            continue
        digest, name = match.group(1).lower(), match.group(2)
        normalized = name[2:] if name.startswith('./') else name
        if normalized == asset_name or Path(normalized).name == asset_name:
            matches.add(digest)
    if not matches:
        raise ValueError(f'Checksum for {asset_name} not found in checksum file')
    if len(matches) > 1:
        raise ValueError(f'Conflicting checksums for {asset_name}')
    return next(iter(matches))


def resolve_github_release(
    spec: dict[str, Any],
    release_data: dict[str, Any],
    manifest_data: dict[str, Any] | None = None,
    checksum_text: str | None = None,
) -> dict[str, Any]:
    repo = spec['github_repo']
    if not REPO_RE.fullmatch(repo):
        raise ValueError(f'Invalid github_repo: {repo}')

    tag = release_data.get('tag_name')
    if not isinstance(tag, str) or not tag:
        raise ValueError('Missing tag_name in GitHub release')

    prefix = spec.get('version_prefix', 'v')
    if prefix:
        if not tag.startswith(prefix):
            raise ValueError(f'Release tag {tag!r} does not start with {prefix!r}')
        version = tag[len(prefix):]
    else:
        version = tag

    if not VERSION_RE.fullmatch(version):
        raise ValueError(f'Unexpected upstream version: {version!r}')

    expected_asset = spec['asset_name'].format(version=version, tag=tag)
    assets = release_data.get('assets')
    if not isinstance(assets, list):
        raise ValueError('Missing assets list in GitHub release')

    matched = [a for a in assets if isinstance(a, dict) and a.get('name') == expected_asset]
    if len(matched) != 1:
        raise ValueError(f'Expected exactly one asset named {expected_asset!r}, found {len(matched)}')
    asset = matched[0]

    download_url = validate_url(
        asset.get('browser_download_url', ''),
        f'https://github.com/{repo}/releases/download/',
    )

    algo = 'sha256'
    digests: dict[str, str] = {}

    raw_digest = asset.get('digest')
    if isinstance(raw_digest, str) and raw_digest:
        if not raw_digest.startswith('sha256:'):
            raise ValueError(f'Unsupported GitHub asset digest format: {raw_digest!r}')
        digests['github_release_digest'] = validate_checksum(raw_digest.split(':', 1)[1], algo)

    if checksum_text is not None:
        digests['checksum_asset'] = parse_checksum_file(checksum_text, expected_asset, algo=algo)

    if manifest_data is not None:
        manifest_spec = spec['manifest']
        m_version = manifest_data.get(manifest_spec.get('version_field', 'version'))
        if m_version != version:
            raise ValueError(
                f'Manifest version {m_version!r} does not match GitHub release {version!r}'
            )
        m_url = get_nested(manifest_data, manifest_spec['asset_url_path'])
        if m_url != download_url:
            raise ValueError(
                f'Manifest URL {m_url!r} does not match GitHub release URL {download_url!r}'
            )
        m_sha = get_nested(manifest_data, manifest_spec['sha256_path'])
        digests['manifest'] = validate_checksum(m_sha, algo)

    if not digests:
        raise ValueError(f'No verified SHA256 source available for {spec["pkgname"]}')

    unique_digests = set(digests.values())
    if len(unique_digests) != 1:
        raise ValueError(f'Conflicting SHA256 digests across sources: {digests}')
    checksum = next(iter(unique_digests))

    source_filename = spec.get('source_filename', '{pkgname}-{version}-{asset_name}').format(
        pkgname=spec['pkgname'],
        version=version,
        tag=tag,
        asset_name=expected_asset,
    )
    if not FILENAME_RE.fullmatch(source_filename):
        raise ValueError(f'Unsafe source_filename: {source_filename!r}')

    return {
        'pkgname': spec['pkgname'],
        'source_type': 'github_release',
        'github_repo': repo,
        'tag': tag,
        'version': version,
        'asset_name': expected_asset,
        'source_filename': source_filename,
        'download_url': download_url,
        'checksum_algo': algo,
        'checksum': checksum,
        'verified_by': sorted(digests.keys()),
    }


def resolve_json_manifest(
    spec: dict[str, Any],
    manifest_data: dict[str, Any],
) -> dict[str, Any]:
    version_path = spec.get('version_path', ['version'])
    raw_version = get_nested(manifest_data, version_path)
    if not isinstance(raw_version, str):
        raise ValueError(f'Unexpected manifest version: {raw_version!r}')

    prefix = spec.get('version_prefix', '')
    if prefix:
        if not raw_version.startswith(prefix):
            raise ValueError(f'Version {raw_version!r} does not start with {prefix!r}')
        version = raw_version[len(prefix):]
    else:
        version = raw_version

    if not VERSION_RE.fullmatch(version):
        raise ValueError(f'Unexpected upstream version: {version!r}')

    download_url = validate_url(
        get_nested(manifest_data, spec.get('url_path', ['url'])),
        spec['allowed_url_prefix'],
    )

    algo = spec.get('checksum_algo', 'sha256')
    checksum_path = spec.get('checksum_path', [algo])
    checksum = validate_checksum(get_nested(manifest_data, checksum_path), algo)

    source_filename = spec['source_filename'].format(
        pkgname=spec['pkgname'],
        version=version,
    )
    if not FILENAME_RE.fullmatch(source_filename):
        raise ValueError(f'Unsafe source_filename: {source_filename!r}')

    return {
        'pkgname': spec['pkgname'],
        'source_type': 'json_manifest',
        'manifest_url': spec['manifest_url'],
        'version': version,
        'source_filename': source_filename,
        'download_url': download_url,
        'checksum_algo': algo,
        'checksum': checksum,
        'verified_by': ['json_manifest'],
    }


def apply_pkgbuild_update(pkgbuild_text: str, resolved: dict[str, Any]) -> str:
    algo = resolved.get('checksum_algo', 'sha256')
    sums_key = f'{algo}sums'
    old_ver_match = re.search(r'^pkgver=(.+)$', pkgbuild_text, re.M)
    old_hash_match = re.search(rf"^{sums_key}=\('([^']+)'\)$", pkgbuild_text, re.M)
    if not old_ver_match or not old_hash_match:
        raise ValueError(f'PKGBUILD must contain single-line pkgver= and {sums_key}=(...)')

    old_version = old_ver_match.group(1).strip()
    old_hash = old_hash_match.group(1).strip().lower()
    version = resolved['version']
    digest = resolved['checksum']

    if version_key(version) < version_key(old_version):
        raise ValueError(f'Refusing upstream version rollback: {old_version} -> {version}')
    if version == old_version and digest != old_hash:
        raise ValueError('Upstream replaced a versioned package; manual review required')

    updated = re.sub(r'^pkgver=.*$', lambda _: f'pkgver={version}', pkgbuild_text, count=1, flags=re.M)
    if version != old_version:
        updated = re.sub(r'^pkgrel=.*$', lambda _: 'pkgrel=1', updated, count=1, flags=re.M)

    source_entry = f"{resolved['source_filename']}::{resolved['download_url']}"
    updated = re.sub(
        r'^source=.*$',
        lambda _: f"source=('{source_entry}')",
        updated,
        count=1,
        flags=re.M,
    )
    updated = re.sub(
        rf'^{sums_key}=.*$',
        lambda _: f"{sums_key}=('{digest}')",
        updated,
        count=1,
        flags=re.M,
    )
    return updated


def update_package(pkg_dir: Path) -> None:
    spec_path = pkg_dir / 'package.json'
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    pkgname = spec['pkgname']
    source_type = spec['source_type']

    if source_type == 'manual':
        print(f'{pkgname}: manual package, skipping upstream check')
        return

    if source_type == 'github_release':
        repo = spec['github_repo']
        release_url = f'https://api.github.com/repos/{repo}/releases/latest'
        release_data = json.loads(fetch(release_url, headers=github_headers()).decode('utf-8'))

        manifest_data = None
        if 'manifest' in spec:
            manifest_data = json.loads(fetch(spec['manifest']['url']).decode('utf-8'))

        checksum_text = None
        if 'checksum_asset' in spec:
            tag = release_data.get('tag_name', '')
            prefix = spec.get('version_prefix', 'v')
            version = tag[len(prefix):] if prefix and tag.startswith(prefix) else tag
            checksum_name = spec['checksum_asset'].format(version=version, tag=tag)
            checksum_assets = [
                a for a in release_data.get('assets', [])
                if isinstance(a, dict) and a.get('name') == checksum_name
            ]
            if len(checksum_assets) != 1:
                raise ValueError(f'Expected checksum asset {checksum_name!r}, found {len(checksum_assets)}')
            checksum_url = validate_url(
                checksum_assets[0].get('browser_download_url', ''),
                f'https://github.com/{repo}/releases/download/',
            )
            checksum_text = fetch(checksum_url).decode('utf-8')

        resolved = resolve_github_release(
            spec,
            release_data,
            manifest_data=manifest_data,
            checksum_text=checksum_text,
        )
    elif source_type == 'json_manifest':
        manifest_data = json.loads(fetch(spec['manifest_url']).decode('utf-8'))
        resolved = resolve_json_manifest(spec, manifest_data)
    else:
        raise ValueError(f'Unsupported source_type {source_type!r} in {spec_path}')

    pkgbuild_path = pkg_dir / 'PKGBUILD'
    updated_pkgbuild = apply_pkgbuild_update(pkgbuild_path.read_text(encoding='utf-8'), resolved)
    pkgbuild_path.write_text(updated_pkgbuild, encoding='utf-8')
    (pkg_dir / 'upstream.json').write_text(
        json.dumps(resolved, indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    print(
        f"{pkgname}: {resolved['version']} ({resolved['checksum_algo']}:{resolved['checksum'][:16]}...) "
        f"[{', '.join(resolved['verified_by'])}]"
    )


def discover_packages(names: list[str]) -> list[Path]:
    if names:
        dirs = [PACKAGES_DIR / name for name in names]
        for path in dirs:
            if not (path / 'package.json').is_file():
                raise FileNotFoundError(f'Package spec not found: {path / "package.json"}')
        return dirs
    return sorted(p.parent for p in PACKAGES_DIR.glob('*/package.json'))


def main(argv: list[str] | None = None) -> None:
    targets = discover_packages(argv if argv is not None else sys.argv[1:])
    if not targets:
        raise ValueError('No packages found under packages/*/')
    for pkg_dir in targets:
        update_package(pkg_dir)


if __name__ == '__main__':
    main()
