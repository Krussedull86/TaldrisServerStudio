"""The signing key script. keytool and GitHub are replaced, so no key or secret is created."""

import contextlib
import io
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import create_android_key as script


class AndroidKeyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / 'key'
        self.calls = []
        self.present = ''
        self.refuse = False
        for item in (
            patch.object(script.subprocess, 'run', self.run_command),
            patch.object(script.shutil, 'which', lambda name: name),
        ):
            item.start()
            self.addCleanup(item.stop)

    def run_command(self, command, **options):
        self.calls.append((command, options))
        if '-genkeypair' in command:
            Path(command[command.index('-keystore') + 1]).write_bytes(b'keystore')
        if command[:3] == ['gh', 'secret', 'set'] and self.refuse:
            raise subprocess.CalledProcessError(1, 'gh')
        listing = self.present if command[0] == 'gh' else 'SHA256: AB:CD'
        return types.SimpleNamespace(stdout=listing)

    def main(self, *args):
        output = io.StringIO()
        with patch('sys.argv', ['script', '--folder', str(self.folder), *args]), contextlib.redirect_stdout(output):
            script.main()
        return output.getvalue()

    def sent(self):
        return {c[3]: o['input'] for c, o in self.calls if c[:3] == ['gh', 'secret', 'set']}

    def test_password_is_never_printed_or_on_a_command_line(self):
        output = self.main()
        password = (self.folder / 'password.txt').read_text().strip()
        self.assertGreaterEqual(len(password), 40)
        self.assertNotIn(password, output)
        self.assertFalse([c for c, _ in self.calls if password in ' '.join(c)])
        self.assertEqual(self.sent()['ANDROID_KEYSTORE_PASSWORD'], password)
        self.assertIn('abcd', output)

    def test_existing_key_is_never_replaced(self):
        self.present = 'ANDROID_KEYSTORE_PASSWORD'
        with self.assertRaises(SystemExit):
            self.main()
        self.assertFalse(self.folder.exists())
        self.present = ''
        self.main()
        before = (self.folder / 'password.txt').read_text()
        with self.assertRaises(SystemExit):
            self.main()
        self.assertEqual((self.folder / 'password.txt').read_text(), before)

    def test_backup_can_be_sent_after_a_failed_upload(self):
        self.refuse = True
        with self.assertRaises(SystemExit):
            self.main()
        self.refuse = False
        self.calls.clear()
        self.main('--upload-backup')
        self.assertEqual(set(self.sent()), set(script.SECRETS))


if __name__ == '__main__':
    unittest.main()
