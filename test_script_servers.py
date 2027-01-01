"""Test servers with their own scripts. Python plays the server; no DayZ program is started."""

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import queue
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psutil
from PySide6.QtWidgets import QApplication, QMessageBox

import script_servers as servers
from script_servers_ui import ScriptServersPage

PYTHON = getattr(sys, '_base_executable', sys.executable)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.logs = self.home / 'profile'
        self.logs.mkdir()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(('0.0.0.0', 0))
            port = s.getsockname()[1]
        self.entry = dict(
            name='Map test',
            start=[PYTHON, '-c', 'import time;time.sleep(30)', 'D:\\maps\\server_map.cfg'],
            folder=str(self.home),
            marker='maps/SERVER_MAP.cfg',
            logs=str(self.logs),
            ready='READY full',
            port=port,
            free_memory_gb=0,
        )
        programs = patch.object(servers, 'PROGRAMS', (Path(PYTHON).name,))
        programs.start()
        self.addCleanup(programs.stop)

    def run_server(self):
        with patch.object(servers, 'other_servers', return_value=[]):
            process = servers.start(self.home, self.entry)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process


class ServerTests(Base):
    def test_list_keeps_good_entries_and_names_the_bad(self):
        self.assertEqual(servers.read_list(self.home), ([], ''))
        bad = {**self.entry, 'name': 'Broken', 'marker': 'cfg'}
        (self.home / 'test_servers.json').write_text(json.dumps([self.entry, bad, 3]))
        found, problem = servers.read_list(self.home)
        self.assertEqual([e['name'] for e in found], ['Map test'])
        self.assertIn('Broken', problem)
        (self.home / 'test_servers.json').write_text('{')
        self.assertEqual(servers.read_list(self.home)[0], [])

    def test_found_by_its_own_configuration_only(self):
        self.assertIsNone(servers.find(self.entry))
        process = self.run_server()
        self.assertEqual(servers.find(self.entry).pid, process.pid)
        self.assertIsNone(servers.find({**self.entry, 'marker': 'maps/other_map.cfg'}))
        with self.assertRaisesRegex(ValueError, 'already running'):
            servers.check_start(self.entry)
        self.assertIn(process.pid, servers.other_servers({**self.entry, 'marker': 'maps/other_map.cfg'}))

    def test_start_is_refused_when_it_would_collide(self):
        with patch.object(servers, 'other_servers', return_value=[1]):
            with self.assertRaisesRegex(ValueError, 'Another DayZ server'):
                servers.check_start(self.entry)
        with patch.object(servers, 'other_servers', return_value=[]):
            servers.check_start(self.entry)
            with self.assertRaisesRegex(ValueError, 'memory is free'):
                servers.check_start({**self.entry, 'free_memory_gb': 100000})
            with self.assertRaisesRegex(ValueError, 'not available'):
                servers.check_start({**self.entry, 'folder': str(self.home / 'gone')})
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind(('0.0.0.0', self.entry['port']))
                with self.assertRaisesRegex(ValueError, 'in use'):
                    servers.check_start(self.entry)

    def test_ready_and_errors_come_from_this_run_only(self):
        old = self.logs / 'script_old.log'
        old.write_text('READY full\nNULL pointer to instance')
        os.utime(old, (time.time() - 900, time.time() - 900))
        self.assertEqual(servers.status(self.home, self.entry)['state'], 'stopped')
        self.run_server()
        now = servers.status(self.home, self.entry)
        self.assertEqual((now['state'], now['errors']), ('starting', []))
        new = self.logs / 'script_new.log'
        new.write_text("loading\nCan't compile \"World\" script module!")
        now = servers.status(self.home, self.entry)
        self.assertEqual((now['state'], len(now['errors'])), ('starting', 1))
        new.write_text('loading\n[MAP] READY full')
        self.assertEqual(servers.status(self.home, self.entry)['state'], 'ready')

    def test_message_from_a_failed_start_is_kept(self):
        self.entry['start'] = [PYTHON, '-c', 'print("Something holds the ports")']
        self.run_server().wait(10)
        self.assertIn('holds the ports', servers.status(self.home, self.entry)['tail'])

    def test_stop_asks_and_never_kills(self):
        with self.assertRaisesRegex(ValueError, 'not running'):
            servers.stop(self.entry)
        process = self.run_server()
        with patch.object(servers, 'close_windows', return_value=1) as close:
            servers.stop(self.entry)
            close.assert_called_once_with(process.pid)
        with patch.object(servers, 'close_windows', return_value=0):
            with self.assertRaisesRegex(ValueError, 'still running'):
                servers.stop(self.entry)
        servers.stop({**self.entry, 'stop_file': str(self.home / 'stop')})
        self.assertEqual((self.home / 'stop').read_text(), '1')
        self.assertTrue(psutil.pid_exists(process.pid))

    def test_helper_runs_once(self):
        helper = self.home / 'guard.py'
        helper.write_text('import time;time.sleep(30)')
        self.entry['helper'] = [PYTHON, str(helper)]
        started = []
        real = servers.launch
        with patch.object(servers, 'launch', side_effect=lambda *a: started.append(real(*a))):
            self.assertTrue(servers.start_helper(self.entry))
            try:
                self.assertFalse(servers.start_helper(self.entry))
            finally:
                started[0].kill()
                started[0].wait()


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_buttons_follow_the_server(self):
        (self.home / 'test_servers.json').write_text(json.dumps([self.entry]))
        studio = SimpleNamespace(manager=SimpleNamespace(home=self.home), guard=lambda f: f(), events=queue.Queue())
        page = ScriptServersPage(studio)
        self.addCleanup(page.deleteLater)
        row = page.rows[0]
        self.assertEqual((row['start'].isHidden(), row['stop'].isHidden()), (False, True))
        self.run_server()
        page.refresh()
        self.assertEqual((row['start'].isHidden(), row['stop'].isHidden()), (True, False))
        with (
            patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel),
            patch.object(servers, 'stop') as stop,
        ):
            page.stop(self.entry)
            stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
