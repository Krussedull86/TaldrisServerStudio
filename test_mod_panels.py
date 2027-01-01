"""Mod panels: target choice, page limits and the panel process. No real panel or server is started."""

import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psutil
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QMessageBox

import mod_panels
from mod_panel_ui import ModPanelPage, allowed
from mod_panels import OWN, SELECTED, PanelProcess, PanelSettings, check_program, target


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'data'
        self.project = self.root / 'weather'
        self.program = self.project / 'bygg/exe/TaldrisPanel.exe'
        self.program.parent.mkdir(parents=True)
        self.program.write_bytes(b'MZ')
        (self.project / 'verktoy').mkdir()
        (self.project / 'verktoy/Bygg.ps1').write_text('')
        self.server = self.make_server('A')

    def make_server(self, name, weather=True):
        root = self.root / name
        folder = root / 'profiles/TaldrisZoneWeather'
        folder.mkdir(parents=True)
        if weather:
            (folder / 'Config_v112.json').write_text('{}')
        return dict(id=name, name='Server ' + name, root=str(root), profiles='profiles')


class TargetTests(Base):
    def test_own_server_needs_the_project_folder(self):
        self.assertEqual(target('weather', self.program, OWN, self.server), ('Weather test server', []))
        loose = self.root / 'x/y/z/TaldrisPanel.exe'
        loose.parent.mkdir(parents=True)
        loose.write_bytes(b'MZ')
        with self.assertRaisesRegex(ValueError, 'project folder'):
            target('weather', loose, OWN, self.server)

    def test_own_server_is_refused_when_the_panel_remembers_another(self):
        (self.project / 'kjoring').mkdir()
        file = self.project / 'kjoring/panel.json'
        file.write_text(json.dumps(dict(profile='D:/live/profiles')))
        with self.assertRaisesRegex(ValueError, 'D:/live/profiles'):
            target('weather', self.program, OWN, self.server)
        file.write_text(json.dumps(dict(profile='')))
        self.assertEqual(target('weather', self.program, OWN, self.server)[1], [])

    def test_selected_server_gets_its_own_profile_folder(self):
        name, arguments = target('weather', self.program, SELECTED, self.server)
        self.assertEqual(name, 'Server A')
        self.assertEqual(arguments[0], '--profil')
        self.assertEqual(Path(arguments[1]), (Path(self.server['root']) / 'profiles').resolve())

    def test_selected_server_without_weather_or_outside_its_folder(self):
        with self.assertRaisesRegex(ValueError, 'has no Taldris Weather settings'):
            target('weather', self.program, SELECTED, self.make_server('B', weather=False))
        with self.assertRaises(ValueError):
            target('weather', self.program, SELECTED, {**self.server, 'profiles': '../elsewhere'})
        with self.assertRaises(ValueError):
            target('weather', self.program, SELECTED, {**self.server, 'root': ''})

    def test_only_the_panel_program_is_accepted(self):
        other = self.root / 'other.exe'
        other.write_bytes(b'MZ')
        for path in (other, self.root / 'TaldrisPanel.exe', 'TaldrisPanel.exe'):
            with self.assertRaises(ValueError):
                check_program('weather', path)
        self.assertEqual(check_program('weather', self.program), str(self.program))

    def test_page_may_only_reach_the_panel(self):
        for url in ('http://localhost:8791/api/live', 'blob:http://localhost:8791/x', 'data:image/png;base64,AA'):
            self.assertTrue(allowed(QUrl(url), 8791), url)
        for url in (
            'http://localhost:8792/',
            'http://localhost.example.com:8791/',
            'https://localhost:8791/',
            'http://example.com/',
            'file:///C:/Windows/win.ini',
        ):
            self.assertFalse(allowed(QUrl(url), 8791), url)

    def test_damaged_settings_are_replaced(self):
        self.home.mkdir()
        (self.home / 'mod_panels.json').write_text('[1')
        settings = PanelSettings(self.home)
        self.assertEqual(settings.read('weather'), {})
        settings.write('weather', program='p')
        settings.write('weather', source=OWN)
        self.assertEqual(settings.read('weather'), dict(program='p', source=OWN))


class ProcessTests(Base):
    """Python plays the panel, and ping plays a test server the panel has started."""

    CODE = (
        'import socket,subprocess,sys,time\n'
        's=socket.create_server(("127.0.0.1",0))\n'
        'p=subprocess.Popen(sys.argv[1:],stdout=subprocess.DEVNULL)\n'
        'print(p.pid,s.getsockname()[1],flush=True)\n'
        'time.sleep(60)\n'
    )

    @unittest.skipUnless(os.name == 'nt', 'the panel is a Windows program')
    def test_port_and_stop_leave_other_programs_alone(self):
        process = PanelProcess('weather', PanelSettings(self.home))
        process.proc = subprocess.Popen(
            [getattr(sys, '_base_executable', sys.executable), '-c', self.CODE, 'ping', '-n', '60', '127.0.0.1'],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(process.proc.stdout.close)
        other, port = map(int, process.proc.stdout.readline().split())
        other = psutil.Process(other)
        try:
            self.assertEqual(process.port(), port)
            process.stop()
            self.assertFalse(process.running())
            self.assertIsNone(process.port())
            self.assertTrue(other.is_running())
        finally:
            other.kill()

    def test_left_behind_process_is_closed_only_when_it_is_the_same(self):
        settings = PanelSettings(self.home)
        process = PanelProcess('weather', settings)
        me = psutil.Process()
        with patch.object(process, 'end') as end:
            settings.write('weather', pid=me.pid, started=me.create_time())
            process.stop_previous()  # another program
            with patch.dict(
                mod_panels.PANELS, weather=mod_panels.PANELS['weather']._replace(program=Path(me.exe()).name)
            ):
                settings.write('weather', started=me.create_time() - 60)
                process.stop_previous()  # a reused process number
                end.assert_not_called()
                settings.write('weather', started=me.create_time())
                process.stop_previous()
                end.assert_called_once()


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.studio = SimpleNamespace(manager=SimpleNamespace(home=self.home), p=self.server, guard=lambda f: f())
        self.page = ModPanelPage(self.studio, 'weather')
        self.addCleanup(self.page.deleteLater)
        self.started = []
        fake = self.page.process
        fake.running = lambda: bool(self.started)
        fake.port = lambda: 8791 if self.started else None
        fake.start = lambda program, arguments: self.started.append(arguments)
        fake.stop = lambda: self.started.clear()
        self.page.show_page = lambda: None

    def open(self, source):
        self.page.use_program(str(self.program))
        self.page.source.setCurrentIndex(self.page.source.findData(source))
        self.page.start()
        self.page.check_started()

    def test_asks_for_the_program_first(self):
        self.assertIn('Choose program', self.page.status.text())
        self.assertEqual(self.page.source.findData(OWN), -1)

    def test_names_the_server_it_controls(self):
        self.open(OWN)
        self.assertIn('Weather test server', self.page.status.text())
        self.assertEqual(self.started, [[]])

    def test_another_server_closes_the_panel_for_the_first(self):
        self.open(SELECTED)
        self.assertIn('Server A', self.page.status.text())
        self.studio.p = self.make_server('B')
        self.page.load()
        self.assertEqual(self.started, [])
        self.assertIsNone(self.page.shown)
        self.assertNotIn('Server A', self.page.status.text())

    def test_unsaved_changes_keep_the_panel_on_its_server(self):
        self.open(SELECTED)
        self.page.dirty = True
        self.studio.p = self.make_server('B')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No):
            self.page.load()
        self.assertEqual(self.page.shown, (SELECTED, 'A'))
        self.assertIn('Server A', self.page.status.text())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            self.page.load()
        self.assertIsNone(self.page.shown)

    def test_own_server_does_not_follow_the_server_tabs(self):
        self.open(OWN)
        self.studio.p = self.make_server('B')
        self.page.load()
        self.assertEqual(self.page.shown, (OWN, ''))

    def test_start_that_takes_too_long_is_given_up(self):
        self.open(OWN)
        self.page.port = None
        self.page.process.port = lambda: None
        self.page.deadline = time.monotonic() - 1
        self.page.check_started()
        self.assertIn('did not start', self.page.status.text())
        self.assertEqual(self.started, [])


if __name__ == '__main__':
    unittest.main()
