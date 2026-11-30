"""Release integrity and rollback checks; only synthetic temporary files."""
import argparse
import importlib.util
import json
import tempfile
import unittest
from zipfile import ZipFile
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('package_windows', Path(__file__).resolve().parent.parent / 'tools/package_windows.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.candidate = self.root / 'build/candidate'
        self.candidate.mkdir(parents=True)
        self.files = ['ShokoAnalytics.exe', 'runtime/python.exe', 'runtime/pythonw.exe', 'runtime/python313.dll', 'app/main.py', 'app/bootstrap.py', 'app/startup_diagnostics.py', 'Проверить запуск.cmd', 'app/shoko/__init__.py']
        for name in self.files:
            path = self.candidate / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(('synthetic ' + name).encode())
        self.manifest = {'version': package.VERSION, 'format': 'python-folder', 'files': {name: package.checksum(self.candidate / name) for name in self.files}}
        self.save_manifest()
        self.override = patch.object(package, 'ROOT', self.root)
        self.override.start()

    def tearDown(self):
        self.override.stop()
        self.temp.cleanup()

    def save_manifest(self):
        (self.candidate / 'build-manifest.json').write_text(json.dumps(self.manifest), encoding='utf-8')

    def load_installer(self):
        spec = importlib.util.spec_from_file_location('build_installer', Path(__file__).resolve().parent.parent / 'tools/build_installer.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_installer_rejects_private_configuration_even_when_manifest_is_valid(self):
        name='app/assets/oauth-desktop.json'
        path=self.candidate/name;path.parent.mkdir(parents=True);path.write_text('synthetic private config')
        self.manifest['files'][name]=package.checksum(path);self.save_manifest()
        with self.assertRaisesRegex(ValueError,'Private data'):
            self.load_installer().prepare(self.candidate,self.root/'setup')

    def add_employee_config(self, extra=None, name='app/assets/oauth-desktop.json'):
        configuration = {'installed': {'client_id': 'synthetic.apps.googleusercontent.com',
            'client_secret': 'synthetic', 'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
            'token_uri': 'https://oauth2.googleapis.com/token'}}
        if extra:
            configuration.update(extra)
        path = self.candidate / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(configuration), encoding='utf-8')
        self.manifest['files'][name] = package.checksum(path)
        self.save_manifest()

    def test_employee_installer_requires_explicit_mode(self):
        self.add_employee_config()
        with self.assertRaisesRegex(ValueError, 'Private data'):
            self.load_installer().prepare(self.candidate, self.root/'public')
        _, include = self.load_installer().prepare(self.candidate, self.root/'private', employee_build=True)
        self.assertIn('oauth-desktop.json', include.read_text(encoding='utf-8-sig'))

    def test_employee_installer_requires_google_client(self):
        with self.assertRaisesRegex(ValueError, 'requires embedded'):
            self.load_installer().prepare(self.candidate, self.root/'setup', employee_build=True)

    def test_employee_installer_rejects_tokens_in_client(self):
        self.add_employee_config({'refresh_token': 'synthetic-user-token'})
        with self.assertRaisesRegex(ValueError, 'normalized Desktop'):
            self.load_installer().prepare(self.candidate, self.root/'setup', employee_build=True)

    def test_employee_installer_still_rejects_user_files(self):
        self.add_employee_config()
        for name in ('app/settings.local.json', 'app/sessions/google.vault', 'app/export.xlsx', 'app/credentials.json', 'app/other/oauth-desktop.json'):
            with self.subTest(name=name):
                path = self.candidate/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('synthetic private data')
                self.manifest['files'][name] = package.checksum(path)
                self.save_manifest()
                with self.assertRaisesRegex(ValueError, 'Private data'):
                    self.load_installer().prepare(self.candidate, self.root/'setup', employee_build=True)
                del self.manifest['files'][name]
                path.unlink()
                self.save_manifest()

    def test_installer_rejects_damaged_payload_before_compilation(self):
        (self.candidate/'runtime/python.exe').write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError,'Build file changed'):
            self.load_installer().prepare(self.candidate,self.root/'setup')

    def test_installer_lists_only_verified_files_in_separate_build_directory(self):
        build_id,include=self.load_installer().prepare(self.candidate,self.root/'setup')
        lines=include.read_text(encoding='utf-8-sig').splitlines()
        self.assertEqual(len(lines),len(self.files)+1)
        self.assertTrue(all('{app}\\builds\\'+build_id in line for line in lines))
        self.assertTrue(all('ignoreversion' in line for line in lines))
        self.assertNotIn('recursesubdirs',include.read_text(encoding='utf-8-sig'))

    def test_public_assets_never_copy_ignored_local_oauth_or_credentials(self):
        source = self.root / 'private-assets'
        source.mkdir()
        for name in ('shoko.ico', 'launcher.manifest', 'windows-version.txt', 'oauth-desktop.json', 'credentials.json', 'unexpected-private.json'):
            (source / name).write_text('synthetic ' + name)
        destination = self.root / 'public-assets'
        package.copy_public_assets(source, destination)
        self.assertEqual({p.name for p in destination.iterdir()}, {'shoko.ico', 'launcher.manifest', 'windows-version.txt'})

    def test_verified_distribution_requires_all_recorded_files(self):
        self.assertEqual(package.verify(self.candidate)['version'], package.VERSION)
        (self.candidate / 'app/main.py').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'Build file changed'):
            package.verify(self.candidate)

    def test_unlisted_source_is_rejected(self):
        (self.candidate / 'app/extra.py').write_text('unlisted')
        with self.assertRaisesRegex(ValueError, 'Unlisted'):
            package.verify(self.candidate)

    def test_missing_runtime_is_rejected_even_if_removed_from_manifest(self):
        del self.manifest['files']['runtime/python313.dll']
        (self.candidate / 'runtime/python313.dll').unlink()
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Required application files'):
            package.verify(self.candidate)

    def test_packaging_paths_cannot_escape_named_directory(self):
        with self.assertRaisesRegex(ValueError, 'must stay inside'):
            package.inside(self.root / 'build/../../outside', self.root / 'build')

    def test_failed_candidate_does_not_replace_existing_distribution(self):
        output = self.root / 'dist/ShokoAnalytics'
        output.mkdir(parents=True)
        (output / 'old.txt').write_text('previous')
        (self.candidate / 'app/main.py').write_text('changed')
        with self.assertRaises(ValueError):
            package.publish(argparse.Namespace(candidate=self.candidate))
        self.assertEqual((output / 'old.txt').read_text(), 'previous')

    def test_failed_rename_restores_previous_distribution(self):
        output = self.root / 'dist/ShokoAnalytics'
        output.mkdir(parents=True)
        (output / 'old.txt').write_text('previous')
        original_rename = Path.rename
        def rename(path, destination):
            if path == self.candidate:
                raise PermissionError('simulated file lock')
            return original_rename(path, destination)
        with patch.object(Path, 'rename', rename), self.assertRaises(PermissionError):
            package.publish(argparse.Namespace(candidate=self.candidate))
        self.assertEqual((output / 'old.txt').read_text(), 'previous')
        self.assertTrue((self.candidate / 'app/main.py').exists())

    def test_archive_failure_does_not_replace_previous_distribution(self):
        output = self.root / 'dist/ShokoAnalytics'
        output.mkdir(parents=True)
        (output / 'old.txt').write_text('previous')
        with patch.object(package, 'ZipFile', side_effect=OSError('simulated disk failure')), self.assertRaises(OSError):
            package.publish(argparse.Namespace(candidate=self.candidate))
        self.assertEqual((output / 'old.txt').read_text(), 'previous')
        self.assertTrue(self.candidate.exists())

    def test_successful_publication_has_verified_zip_and_preserves_old_folder(self):
        output = self.root / 'dist/ShokoAnalytics'
        output.mkdir(parents=True)
        (output / 'old.txt').write_text('previous')
        cache = self.candidate / 'app/__pycache__/generated.pyc'
        cache.parent.mkdir()
        cache.write_bytes(b'generated by test subprocess')
        package.publish(argparse.Namespace(candidate=self.candidate))
        self.assertEqual(package.verify(output)['version'], package.VERSION)
        self.assertFalse(cache.exists())
        previous = list((self.root / 'build').glob('previous-distribution-*'))
        self.assertEqual(len(previous), 1)
        self.assertEqual((previous[0] / 'old.txt').read_text(), 'previous')
        archive = self.root / ('dist/ShokoAnalytics-' + package.VERSION + '-Windows.zip')
        with ZipFile(archive) as zipped:
            self.assertIsNone(zipped.testzip())
            self.assertEqual(zipped.read('ShokoAnalytics/app/main.py'), b'synthetic app/main.py')
        result = json.loads((self.root / 'runtime/portable-build/build-result.json').read_text())
        self.assertEqual(result['zip_sha256'], package.checksum(archive))
