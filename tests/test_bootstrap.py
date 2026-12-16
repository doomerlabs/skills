import hashlib
import importlib.util
import io
import json
import ssl
from pathlib import Path
import tarfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('installer', ROOT / 'scripts/install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class BootstrapTests(unittest.TestCase):
    def test_watcher_outage_preserves_authorized_work_and_permissions(self):
        text = ' '.join((ROOT / 'skills/doomer/SKILL.md').read_text(encoding='utf-8').split())
        registration = text.split('### Editing another repository', 1)[1].split('### Reading and responding to reviews', 1)[0]
        for requirement in [
            'Review failures stop review handling, not the user\'s task.',
            'including edits, commits, and PR creation',
            'unless the user explicitly required waiting for review',
            'For failures other than automatic Quick timeouts, disclose unavailable review coverage in the final answer',
        ]:
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, text)
        for requirement in [
            'Attempt registration before editing.',
            'For connection-level failures, including connection refused, request normal sandbox escalation once when sandboxing could be responsible, before treating the watcher as unavailable.',
            'connection refused, a missing socket, or an unknown control key',
            'continue the user\'s authorized work with automatic review unavailable',
            'Respect permission denials; do not bypass denied commands or upload consent.',
            'Do not claim those edits were reviewed',
            'Respect any explicit user requirement to wait for review.',
        ]:
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, registration)
        self.assertNotIn('Wait for success before editing.', registration)
        self.assertNotIn('registration is denied or fails, do not bypass it', registration)

    def test_quick_timeout_stops_silently_without_claiming_success(self):
        text = ' '.join((ROOT / 'skills/doomer/SKILL.md').read_text(encoding='utf-8').split())
        rule = text.split('### Automatic Quick review timeouts', 1)[1].split('### Other failures', 1)[0]
        for requirement in [
            '`quick_timed_out: true`', '`continue_task`', 'review did not finish before watch stopped',
            'Do not retry', 'out of progress updates and the final answer',
            'Never claim the review succeeded', 'service advisories normally',
            'if the user asks for review status', 'wait before delivering',
            'throughout the results loop',
        ]:
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, rule)
        self.assertIn('only for the current turn', text)
        self.assertIn('After new edits, read results again', text)
        self.assertNotIn('When delivering work with unreviewed edits, disclose unavailable review coverage in the final answer.', text)

    def test_installer_is_pinned_and_scope_requires_a_choice(self):
        guide = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
        self.assertRegex(guide, r'skills/[a-f0-9]{40}/scripts/install.py')
        self.assertIn(hashlib.sha256((ROOT / 'scripts/install.py').read_bytes()).hexdigest(), guide)
        self.assertIn('ask personal versus team and wait', guide)
        self.assertIn('returns another protocol', guide)

    def test_install_guide_preserves_authorized_work_when_review_is_blocked(self):
        guide = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
        self.assertIn('continue authorized local edits and tests by default', guide)
        self.assertIn('Do not ask whether to continue.', guide)
        self.assertNotIn('ask once whether to continue local edits', guide)

    def test_summarized_instructions_recover_from_original(self):
        guide = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
        self.assertIn('curl -fsSL https://doomer.ai/install.md', guide)
        self.assertIn('all 64 checksum characters', guide)
        self.assertIn('Never reconstruct', guide)
        self.assertIn('unauthenticated HTTPS', guide)
        self.assertIn('same URL', guide)
        self.assertIn('Honor host or user access denials', guide)
        self.assertIn('installer URL and digest must equal', guide)

    def test_macos_download_loads_system_ca_bundle(self):
        loaded_contexts = []

        def record_roots(context, **kwargs):
            loaded_contexts.append((context, kwargs))

        response = MagicMock()
        response.url = 'https://example.invalid/file'
        response.read.return_value = b'verified'
        response.__enter__.return_value = response
        with patch.object(installer.platform, 'system', return_value='Darwin'), \
                patch.object(installer.ssl.SSLContext, 'load_verify_locations', new=record_roots), \
                patch.object(installer.Path, 'is_file', return_value=True), \
                patch.dict(installer.os.environ, {}, clear=True), \
                patch.object(installer.urllib.request, 'urlopen', return_value=response) as open_url:
            self.assertEqual(installer.download(response.url, 100), b'verified')
            context = open_url.call_args.kwargs['context']
            self.assertEqual(loaded_contexts, [(context, {'cafile': '/etc/ssl/cert.pem'})])
            self.assertIsInstance(context, ssl.SSLContext)
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_explicit_ca_bundle_is_preserved(self):
        response = MagicMock()
        response.url = 'https://example.invalid/file'
        response.read.return_value = b'verified'
        response.__enter__.return_value = response
        with patch.object(installer.platform, 'system', return_value='Darwin'), \
                patch.object(installer.ssl.SSLContext, 'load_verify_locations') as load_roots, \
                patch.dict(installer.os.environ, {'SSL_CERT_FILE': '/custom/roots.pem'}, clear=True), \
                patch.object(installer.urllib.request, 'urlopen', return_value=response) as open_url:
            installer.download(response.url, 100)
            load_roots.assert_not_called()
            context = open_url.call_args.kwargs['context']
            self.assertIsInstance(context, ssl.SSLContext)
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_stable_channel_avoids_api_discovery_and_verifies_archive(self):
        archive = b'fixture archive'
        version = '2026.11.7.5'
        name = f'doomer_{version}_linux_amd64.tar.gz'
        for failure in [None, 'checksum', 'version']:
            with self.subTest(failure=failure):
                asset_url = f'https://downloads.doomer.ai/cli/releases/{version}/{name}'
                channel = {'schema_version': 1, 'version': version, 'assets': {'linux_amd64': {
                    'url': asset_url if failure != 'version' else asset_url.replace(version, '2026.11.7.4'),
                    'sha256': hashlib.sha256(archive if failure != 'checksum' else b'changed').hexdigest()}}}
                with patch.object(installer.platform, 'system', return_value='Linux'), \
                        patch.object(installer.platform, 'machine', return_value='x86_64'), \
                        patch('sys.argv', ['install.py', '--repo', '/test/repo']), \
                        patch.object(installer, 'download', side_effect=[json.dumps(channel).encode(), archive]) as download, \
                        patch.object(installer, 'extract_binary', return_value=b'fixture binary'), \
                        patch.object(installer.subprocess, 'check_output', return_value=b'{"managed_protocol":2}'), \
                        patch.object(installer.subprocess, 'run') as run:
                    if failure is None:
                        installer.main()
                        self.assertEqual(run.call_args.args[0][1:], ['install', '--runtime', '--repo', '/test/repo'])
                    else:
                        with self.assertRaises(ValueError):
                            installer.main()
                        run.assert_not_called()
                    expected_calls = [(installer.STABLE_CHANNEL, 1024 * 1024)]
                    if failure != 'version':
                        expected_calls.append((asset_url + '?download=1', installer.MAX_ARCHIVE))
                    self.assertEqual([call.args for call in download.call_args_list], expected_calls)
                    self.assertNotIn('api.github.com', installer.STABLE_CHANNEL)

    def test_archive_accepts_only_a_regular_executable(self):
        def archive(name='./doomer', kind=tarfile.REGTYPE, extra=False):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w:gz') as tar:
                member = tarfile.TarInfo(name)
                member.type = kind
                member.mode = 0o755
                member.size = 3 if kind == tarfile.REGTYPE else 0
                member.linkname = '/tmp/untrusted'
                tar.addfile(member, io.BytesIO(b'bin') if member.size else None)
                if extra:
                    tar.addfile(tarfile.TarInfo('unexpected'))
            return data.getvalue()
        self.assertEqual(installer.extract_binary(archive()), b'bin')
        for data in [archive('../doomer'), archive(kind=tarfile.SYMTYPE), archive(extra=True)]:
            with self.assertRaises(ValueError):
                installer.extract_binary(data)

    def test_archive_accepts_the_published_documentation_layout(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz') as tar:
            for name in ['./', './docs/']:
                member = tarfile.TarInfo(name)
                member.type = tarfile.DIRTYPE
                tar.addfile(member)
            for name in ['./LICENSE', './README.md', './docs/release.md', './docs/trust-model.md', './doomer']:
                member = tarfile.TarInfo(name)
                member.mode = 0o755 if name == './doomer' else 0o644
                member.size = 3
                tar.addfile(member, io.BytesIO(b'bin'))
        self.assertEqual(installer.extract_binary(data.getvalue()), b'bin')


if __name__ == '__main__':
    unittest.main()
