import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    'update', Path(__file__).resolve().parents[1] / 'scripts/update.py'
)
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 64
        self.sha512 = 'e' * 128
        self.spec = {
            'pkgname': 'herdr',
            'source_type': 'github_release',
            'github_repo': 'herdrdev/herdr',
            'asset_name': 'herdr-linux-x86_64',
            'source_filename': 'herdr-{version}-x86_64',
            'version_prefix': 'v',
            'manifest': {
                'url': 'https://herdr.dev/latest.json',
                'version_field': 'version',
                'asset_url_path': ['assets', 'linux-x86_64'],
                'sha256_path': ['sha256', 'linux-x86_64'],
            },
        }
        self.url = 'https://github.com/herdrdev/herdr/releases/download/v0.9.5/herdr-linux-x86_64'
        self.release = {
            'tag_name': 'v0.9.5',
            'assets': [
                {
                    'name': 'herdr-linux-x86_64',
                    'browser_download_url': self.url,
                    'digest': f'sha256:{self.sha}',
                }
            ],
        }
        self.manifest = {
            'version': '0.9.5',
            'assets': {'linux-x86_64': self.url},
            'sha256': {'linux-x86_64': self.sha},
        }
        self.pkgbuild = (
            "pkgname=herdr\n"
            "pkgver=0.9.4\n"
            "pkgrel=2\n"
            "source=('herdr-0.9.4-x86_64::https://github.com/herdrdev/herdr/releases/download/v0.9.4/herdr-linux-x86_64')\n"
            f"sha256sums=('{'b' * 64}')\n"
        )

    def test_resolve_with_github_and_manifest_cross_check(self):
        resolved = update.resolve_github_release(
            self.spec, self.release, manifest_data=self.manifest
        )
        self.assertEqual(resolved['version'], '0.9.5')
        self.assertEqual(resolved['checksum_algo'], 'sha256')
        self.assertEqual(resolved['checksum'], self.sha)
        self.assertEqual(resolved['source_filename'], 'herdr-0.9.5-x86_64')
        self.assertEqual(resolved['verified_by'], ['github_release_digest', 'manifest'])

    def test_reject_manifest_mismatch(self):
        bad_sha_manifest = {
            'version': '0.9.5',
            'assets': {'linux-x86_64': self.url},
            'sha256': {'linux-x86_64': 'c' * 64},
        }
        with self.assertRaises(ValueError):
            update.resolve_github_release(
                self.spec, self.release, manifest_data=bad_sha_manifest
            )

        bad_ver_manifest = dict(self.manifest, version='0.9.6')
        with self.assertRaises(ValueError):
            update.resolve_github_release(
                self.spec, self.release, manifest_data=bad_ver_manifest
            )

        bad_url_manifest = {
            'version': '0.9.5',
            'assets': {'linux-x86_64': 'https://evil.example/herdr'},
            'sha256': {'linux-x86_64': self.sha},
        }
        with self.assertRaises(ValueError):
            update.resolve_github_release(
                self.spec, self.release, manifest_data=bad_url_manifest
            )

    def test_checksum_asset_parsing_and_cross_check(self):
        text = f"{'d' * 64}  other-file.tar.gz\n{self.sha} *./herdr-linux-x86_64\n"
        resolved = update.resolve_github_release(
            self.spec, self.release, checksum_text=text
        )
        self.assertEqual(resolved['checksum'], self.sha)
        self.assertEqual(resolved['verified_by'], ['checksum_asset', 'github_release_digest'])

        tampered = f"{'f' * 64}  herdr-linux-x86_64\n"
        with self.assertRaises(ValueError):
            update.resolve_github_release(
                self.spec, self.release, checksum_text=tampered
            )

    def test_resolve_json_manifest_with_sha512(self):
        manifest_spec = {
            'pkgname': 'antigravity-cli',
            'source_type': 'json_manifest',
            'manifest_url': 'https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json',
            'allowed_url_prefix': 'https://storage.googleapis.com/antigravity-public/antigravity-cli/',
            'checksum_algo': 'sha512',
            'source_filename': 'antigravity-cli-{version}-x86_64.tar.gz',
        }
        payload = {
            'version': '1.5.19',
            'url': 'https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.19-123/linux-x64/cli_linux_x64.tar.gz',
            'sha512': self.sha512,
        }
        resolved = update.resolve_json_manifest(manifest_spec, payload)
        self.assertEqual(resolved['version'], '1.5.19')
        self.assertEqual(resolved['checksum_algo'], 'sha512')
        self.assertEqual(resolved['checksum'], self.sha512)

        pkgbuild = (
            "pkgname=antigravity-cli\n"
            "pkgver=1.5.18\n"
            "pkgrel=1\n"
            "source=('antigravity-cli-1.5.18-x86_64.tar.gz::https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.18-1/linux-x64/cli_linux_x64.tar.gz')\n"
            f"sha512sums=('{'d' * 128}')\n"
        )
        updated = update.apply_pkgbuild_update(pkgbuild, resolved)
        self.assertIn('pkgver=1.5.19\n', updated)
        self.assertIn(f"sha512sums=('{self.sha512}')\n", updated)

        bad_url = dict(payload, url='https://evil.example/cli_linux_x64.tar.gz')
        with self.assertRaises(ValueError):
            update.resolve_json_manifest(manifest_spec, bad_url)

    def test_reject_unsafe_version_and_download_url(self):
        bad_release = dict(self.release, tag_name='v$(id)')
        with self.assertRaises(ValueError):
            update.resolve_github_release(self.spec, bad_release)

        bad_url_release = {
            'tag_name': 'v0.9.5',
            'assets': [
                {
                    'name': 'herdr-linux-x86_64',
                    'browser_download_url': 'https://evil.example/herdr-linux-x86_64',
                    'digest': f'sha256:{self.sha}',
                }
            ],
        }
        with self.assertRaises(ValueError):
            update.resolve_github_release(self.spec, bad_url_release)

    def test_apply_pkgbuild_update_bumps_version_and_resets_pkgrel(self):
        resolved = update.resolve_github_release(
            self.spec, self.release, manifest_data=self.manifest
        )
        updated = update.apply_pkgbuild_update(self.pkgbuild, resolved)
        self.assertIn('pkgver=0.9.5\n', updated)
        self.assertIn('pkgrel=1\n', updated)
        self.assertIn(f"source=('herdr-0.9.5-x86_64::{self.url}')\n", updated)
        self.assertIn(f"sha256sums=('{self.sha}')\n", updated)

    def test_reject_version_rollback_and_same_version_hash_replacement(self):
        older = {
            'version': '0.9.3',
            'source_filename': 'herdr-0.9.3-x86_64',
            'download_url': self.url,
            'checksum_algo': 'sha256',
            'checksum': self.sha,
        }
        with self.assertRaises(ValueError):
            update.apply_pkgbuild_update(self.pkgbuild, older)

        same_ver_diff_hash = {
            'version': '0.9.4',
            'source_filename': 'herdr-0.9.4-x86_64',
            'download_url': self.url,
            'checksum_algo': 'sha256',
            'checksum': 'c' * 64,
        }
        with self.assertRaises(ValueError):
            update.apply_pkgbuild_update(self.pkgbuild, same_ver_diff_hash)

    def test_numeric_version_comparison(self):
        self.assertGreater(update.version_key('0.10.0'), update.version_key('0.9.5'))
        self.assertGreater(update.version_key('1.0.0'), update.version_key('0.99.9'))


if __name__ == '__main__':
    unittest.main()
