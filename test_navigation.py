"""Page registry, setup checks and the overview. No agent, server or Steam process is started."""

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication, QPushButton, QWidget

import icons
from integration import IntegratedStudio
from navigation import PAGES
from responsive_layout import ActionLayout
from setup_checks import setup_checks


class SetupCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = dict(root=str(self.root), config='serverDZ.cfg', profiles='profiles', mods=[])

    def states(self):
        return {check.key: check.state for check in setup_checks(self.profile)}

    def test_missing_folder_is_the_only_first_step(self):
        self.profile['root'] = ''
        self.assertEqual(self.states(), {'folder': 'todo'})

    def test_complete_server_has_nothing_to_fix(self):
        (self.root / 'DayZServer_x64.exe').write_bytes(b'MZ')
        (self.root / 'serverDZ.cfg').write_text('steamQueryPort = 27016;')
        (self.root / '@CF').mkdir()
        self.profile['mods'] = [dict(folder='@CF', id='1', enabled=True)]
        self.assertEqual(self.states(), dict(server='ok', config='ok', query='ok', mods='ok', rcon='optional'))

    def test_commented_port_and_missing_mod_need_attention(self):
        (self.root / 'serverDZ.cfg').write_text('// steamQueryPort = 27016;')
        self.profile['mods'] = [
            dict(folder='@Gone', id='1', enabled=True),
            dict(folder='@Off', id='2', enabled=False),
        ]
        states = self.states()
        self.assertEqual((states['server'], states['query'], states['mods']), ('todo', 'todo', 'todo'))
        self.assertIn('@Gone', next(c.detail for c in setup_checks(self.profile) if c.key == 'mods'))

    def test_every_fix_leads_to_a_real_page(self):
        for check in setup_checks(self.profile):
            self.assertIn(check.page, PAGES)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_page_has_an_icon(self):
        for key in PAGES:
            self.assertFalse(icons.pixmap(key, '#ffffff').isNull())

    def test_hidden_buttons_leave_no_gap(self):
        host = QWidget()
        row = ActionLayout()
        hidden, shown = QPushButton('Hidden'), QPushButton('Shown')
        row.addWidget(hidden)
        row.addWidget(shown)
        host.setLayout(row)
        hidden.hide()
        host.resize(400, 60)
        host.show()
        self.app.processEvents()
        self.assertEqual(shown.x(), 0)
        host.close()

    def test_overview_follows_server_state_and_selected_server(self):
        with tempfile.TemporaryDirectory() as folder:
            w = IntegratedStudio(Path(folder) / 'data')
            try:
                w.show()
                w.go('overview')
                self.assertFalse(w.start_btn.isHidden())
                self.assertTrue(w.stop_btn.isHidden())
                self.assertTrue(w.live_tiles.isHidden())
                w.manager.running = lambda p: True
                w.live = lambda p: dict(health=dict(responding=True, players=3, max_players=40), cpu_percent=0.0)
                w.render_overview()
                self.assertTrue(w.start_btn.isHidden())
                self.assertFalse(w.stop_btn.isHidden())
                self.assertEqual(w.metrics['players'][0].text(), '3 / 40')
                self.assertEqual(w.metrics['cpu'][0].text(), '0 %')
                self.assertEqual(w.metrics['memory'][0].text(), 'No data')
                w.manager.running = lambda p: False
                w.manager.add()
                w.load()
                w.server_tabs.setCurrentIndex(1)
                self.assertIs(w.p, w.manager.state['servers'][1])
                with self.assertRaises(ValueError):
                    w.add_page('overview', QWidget())
            finally:
                w.timer.stop()
                w.close()
