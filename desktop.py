"""ServerLab — native Qt desktop interface."""

from release_info import VERSION
import sys
import os
import json
import queue
import time
import shutil
import uuid
import subprocess
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QIcon, QColor, QPainter, QPen, QBrush, QPixmap, QDesktopServices, QFont
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QFileDialog,
    QMessageBox,
    QInputDialog,
    QCheckBox,
    QFormLayout,
    QScrollArea,
    QGraphicsView,
    QGraphicsScene,
    QGraphicsItem,
    QSplitter,
    QTabBar,
)
import icons
import theme
from navigation import PAGES, Sidebar
from theme import STYLE, apply_theme  # noqa: F401
from core import Manager, validate, local_path, mod_load_mode
from server_diagnostics import describe, current_logs


def label(text, style=None):
    w = QLabel(text)
    w.setWordWrap(True)
    if style:
        w.setObjectName(style)
    return w


def button(text, fn, kind=None, icon=None):
    b = QPushButton(text.replace('&', '&&'))  # Qt treats one '&' as a mnemonic
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(fn)
    b.setMinimumHeight(34)
    if kind:
        b.setObjectName(kind)
    if icon:
        color = {'primary': '#08231d', 'danger': theme.DANGER}.get(kind, theme.TEXT)
        b.setIcon(icons.icon(icon, color))
    return b


def button_row(*buttons):
    """Buttons at their natural width, wrapped onto more lines when space is short."""
    from responsive_layout import ActionLayout

    row = ActionLayout()
    for b in buttons:
        row.addWidget(b)
    return row


def card(title, desc=None):
    f = QFrame()
    f.setObjectName('card')
    l = QVBoxLayout(f)
    l.setContentsMargins(18, 16, 18, 16)
    l.setSpacing(10)
    l.addWidget(label(title, 'cardtitle'))
    if desc:
        l.addWidget(label(desc, 'muted'))
    return f, l


class MapView(QGraphicsView):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(theme.FIELD))
        self.setMinimumHeight(340)

    def wheelEvent(self, e):
        scale = self.transform().m11()
        factor = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        if 0.08 < scale * factor < 30:
            self.scale(factor, factor)

    def mouseDoubleClickEvent(self, e):
        p = self.mapToScene(e.position().toPoint())
        if 0 <= p.x() <= 1000 and 0 <= p.y() <= 1000:
            self.owner.add_marker(p.x() / 1000, p.y() / 1000)

    def render_map(self):
        s = self.scene()
        s.clear()
        p = self.owner.p
        path = p.get('map_image', '')
        image = QPixmap(path) if path else QPixmap()
        if not image.isNull():
            s.addPixmap(image.scaled(1000, 1000, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        else:
            s.addRect(0, 0, 1000, 1000, QPen(QColor('#33475b')), QBrush(QColor('#12212c')))
            t = s.addText('ADD YOUR MAP IMAGE', QFont('Segoe UI', 18))
            t.setDefaultTextColor(QColor('#507084'))
            t.setPos(285, 470)
        for i in range(11):
            k = i * 100
            pen = QPen(QColor(120, 171, 188, 45))
            s.addLine(k, 0, k, 1000, pen)
            s.addLine(0, k, 1000, k, pen)
        for m in p['markers']:
            x = m['x'] / p['map_size'] * 1000
            y = (1 - m['z'] / p['map_size']) * 1000
            s.addEllipse(x - 6, y - 6, 12, 12, QPen(QColor('#b2ffe9')), QBrush(QColor('#61e2bb')))
            t = s.addText(m['name'], QFont('Segoe UI', 11))
            t.setDefaultTextColor(QColor('#e6fff8'))
            t.setPos(x + 10, y - 17)
            t.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        s.setSceneRect(QRectF(-20, -20, 1040, 1040))
        self.reset_view()

    def reset_view(self):
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)


class Studio(QMainWindow):
    def __init__(self, home=None):
        super().__init__()
        self.setWindowTitle('ServerLab • ' + VERSION)
        self.resize(1440, 940)
        self.setMinimumSize(900, 600)
        self.events = queue.Queue()
        self.manager = getattr(self, 'manager_class', Manager)(
            home or Path(os.getenv('LOCALAPPDATA', Path.home())) / 'TaldrisServerStudio', self.events.put
        )
        self.p = self.manager.state['servers'][0]
        self.deadlines = {}
        self.log_signature = None
        self.pages = {}
        self.current_page = None
        shell = QWidget()
        shell.setObjectName('shell')
        self.setCentralWidget(shell)
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = Sidebar(self.go)
        outer.addWidget(self.sidebar)
        main = QVBoxLayout()
        main.setContentsMargins(24, 14, 24, 14)
        main.setSpacing(14)
        outer.addLayout(main, 1)
        # The one place to choose a server. Hidden on pages that apply to the whole application.
        self.server_bar = QWidget()
        servers = QHBoxLayout(self.server_bar)
        servers.setContentsMargins(0, 0, 0, 0)
        self.server_tabs = QTabBar()
        self.server_tabs.setExpanding(False)
        self.server_tabs.setUsesScrollButtons(True)
        self.server_tabs.setDrawBase(False)
        self.server_tabs.setAccessibleName('Server')
        self.server_tabs.currentChanged.connect(self.select)
        servers.addWidget(self.server_tabs, 1)
        servers.addWidget(button('New server', self.new_server, icon='add'))
        main.addWidget(self.server_bar)
        headings = QVBoxLayout()
        headings.setSpacing(2)
        self.heading = label('Overview', 'title')
        headings.addWidget(self.heading)
        self.summary = label('', 'muted')
        headings.addWidget(self.summary)
        main.addLayout(headings)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        self.overview()
        self.map_page()
        self.mods_page()
        self.logs_page()
        self.config_page()
        self.backups_page()
        self.automation_page()
        self.settings_page()
        self.statusBar().showMessage('Local management • No external services connected')
        self.load()
        self.go('overview')
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)
        self.tick()

    def guard(self, fn):
        try:
            return fn()
        except Exception as e:
            QMessageBox.warning(self, 'ServerLab', str(e))

    def action(self, fn):
        return lambda: self.guard(fn)

    def page(self, key):
        """Create and register an empty page, returning its layout."""
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.add_page(key, w)
        return layout

    def add_page(self, key, widget):
        if key not in PAGES or key in self.pages:
            raise ValueError('Unknown or duplicate page: ' + key)
        self.pages[key] = widget
        self.stack.addWidget(widget)
        self.sidebar.reveal(key)

    def go(self, key):
        self.current_page = key
        self.stack.setCurrentWidget(self.pages[key])
        self.heading.setText(PAGES[key].title)
        self.summary.setText(PAGES[key].summary)
        self.server_bar.setVisible(PAGES[key].per_server)
        self.sidebar.select(key)
        if key == 'overview':
            self.refresh_setup_checks()
        if key == 'backups':
            self.refresh_backups()
        if key == 'map':
            QTimer.singleShot(0, self.map.reset_view)

    def sync_server_tabs(self):
        self.server_tabs.blockSignals(True)
        profiles = self.manager.state['servers']
        keys = [self.server_tabs.tabData(i) for i in range(self.server_tabs.count())]
        if keys != [p['id'] for p in profiles]:
            while self.server_tabs.count():
                self.server_tabs.removeTab(0)
            for p in profiles:
                self.server_tabs.setTabData(self.server_tabs.addTab(''), p['id'])
        for i, p in enumerate(profiles):
            text, color = self.server_state(p)
            name = p['name'].replace('&', '&&')
            if self.server_tabs.tabText(i) != name:
                self.server_tabs.setTabText(i, name)
            self.server_tabs.setTabToolTip(i, text + '\n' + (p.get('root', '') or 'No server folder chosen'))
            self.server_tabs.setTabIcon(i, QIcon(icons.dot(QColor(color))))
            if p['id'] == self.p['id']:
                self.server_tabs.setCurrentIndex(i)
        self.server_tabs.blockSignals(False)

    def live(self, p):
        """Runtime values from the background agent; empty when none is connected."""
        return {}

    def server_state(self, p):
        """Plain-language status and its colour, shared by tabs, overview and table."""
        if p['id'] in self.manager.busy:
            return 'Job in progress', theme.WARNING
        if not self.manager.running(p):
            return 'Stopped', theme.STOPPED
        if not p.get('query_enabled', True):
            return 'Running as a local test', theme.ACCENT
        if self.live(p).get('health', {}).get('responding'):
            return 'Running and answering Steam queries', theme.ACCENT
        return 'Running, no Steam query answer yet', theme.WARNING

    def update_server(self, p=None):
        self.manager.job(p or self.p, self.manager.update)

    def overview(self):
        outer = self.page('overview')
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        l = QVBoxLayout(content)
        l.setContentsMargins(0, 0, 4, 0)
        l.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        f = QFrame()
        f.setObjectName('card')
        c = QVBoxLayout(f)
        c.setContentsMargins(18, 16, 18, 16)
        c.setSpacing(8)
        status = QHBoxLayout()
        status.setSpacing(10)
        self.server_dot = QLabel()
        status.addWidget(self.server_dot)
        self.server_status = label('Stopped', 'cardtitle')
        status.addWidget(self.server_status, 1)
        c.addLayout(status)
        self.launch_detail = label('', 'muted')
        self.launch_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.addWidget(self.launch_detail)
        self.start_btn = button('Start server', self.action(lambda: self.manager.start(self.p)), 'primary', 'start')
        self.connect_btn = button('Connect locally', self.action(self.connect_local), icon='connect')
        self.launch_log_btn = button('Open startup log', self.action(self.show_launch_log), icon='logs')
        self.stop_btn = button('Force stop', self.stop, 'danger', 'stop')
        # Countdown actions need the background agent, so the plain local window has none.
        self.countdown_btns = []
        if hasattr(self, 'countdown'):
            self.countdown_btns = [
                button('Restart…', self.action(lambda: self.countdown('restart')), icon='restart'),
                button('Stop with warning…', self.action(lambda: self.countdown('stop')), icon='stop'),
            ]
        c.addLayout(
            button_row(self.start_btn, *self.countdown_btns, self.connect_btn, self.launch_log_btn, self.stop_btn)
        )
        l.addWidget(f)

        self.live_tiles = QWidget()
        tiles = QHBoxLayout(self.live_tiles)
        tiles.setContentsMargins(0, 0, 0, 0)
        tiles.setSpacing(10)
        self.metrics = {}
        for key, title in [
            ('players', 'Players'),
            ('fps', 'Server FPS'),
            ('memory', 'Memory'),
            ('cpu', 'CPU'),
            ('restart', 'Next restart'),
        ]:
            tile = QFrame()
            tile.setObjectName('card')
            t = QVBoxLayout(tile)
            t.setContentsMargins(14, 10, 14, 10)
            t.setSpacing(2)
            t.addWidget(label(title, 'muted'))
            value = label('', 'metric')
            t.addWidget(value)
            foot = label('', 'muted')
            t.addWidget(foot)
            t.addStretch()
            tiles.addWidget(tile, 1)
            self.metrics[key] = (value, foot)
        l.addWidget(self.live_tiles)

        from core_bars import CoreBars

        self.core_card, cores = card('CPU cores')
        self.core_total = label('', 'muted')
        cores.addWidget(self.core_total)
        self.core_bars = CoreBars()
        cores.addWidget(self.core_bars)
        l.addWidget(self.core_card)

        self.all_servers = QTableWidget(0, 5)
        self.all_servers.setHorizontalHeaderLabels(['Server', 'Status', 'Game port', 'Steam query', 'Folder'])
        self.all_servers.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.all_servers.setSelectionBehavior(QAbstractItemView.SelectRows)
        for column, mode in enumerate([QHeaderView.ResizeToContents] * 4 + [QHeaderView.Stretch]):
            self.all_servers.horizontalHeader().setSectionResizeMode(column, mode)
        self.all_servers.setTextElideMode(Qt.ElideMiddle)
        self.all_servers.setWordWrap(False)
        self.all_servers.verticalHeader().hide()
        self.all_servers.verticalHeader().setDefaultSectionSize(32)
        self.all_servers.setShowGrid(False)
        self.all_servers.setToolTip('Double-click a server to select it.')
        self.all_servers.cellDoubleClicked.connect(lambda row, column: self.server_tabs.setCurrentIndex(row))
        l.addWidget(self.all_servers)

        row = QHBoxLayout()
        row.setSpacing(14)
        setup, setup_layout = card('Server setup')
        self.setup_summary = label('', 'muted')
        setup_layout.addWidget(self.setup_summary)
        self.setup_rows = QVBoxLayout()
        self.setup_rows.setSpacing(4)
        setup_layout.addLayout(self.setup_rows)
        setup_layout.addStretch()
        self.setup_shown = None
        row.addWidget(setup, 1)
        activity, a = card('Activity')
        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setMaximumBlockCount(1000)
        self.activity.setMinimumHeight(170)
        self.activity.setPlaceholderText('Startup, updates, backups and errors appear here.')
        a.addWidget(self.activity)
        row.addWidget(activity, 1)
        l.addLayout(row, 1)

        f, c = card('Maintenance', 'Stop the server before updating or creating a backup.')
        tools = [
            button('Update server and mods', self.action(lambda: self.update_server()), icon='setup'),
            button('Create backup', self.action(lambda: self.manager.job(self.p, self.manager.backup)), icon='backups'),
        ]
        if hasattr(self, 'fix_dependencies'):
            tools.append(button('Fix dependencies…', self.action(lambda: self.fix_dependencies())))
        self.maintenance_btns = tools[:2]
        c.addLayout(button_row(*tools))
        l.addWidget(f)

    def render_live(self, live, record):
        health = live.get('health', {})
        if health.get('responding'):
            self.set_metric('players', f'{health.get("players", 0)} / {health.get("max_players", "?")}')
        else:
            self.set_metric('players', '', 'Waiting for a Steam query')
        fps = ((live.get('telemetry') or {}).get('sample') or {}).get('engine_fps')
        self.set_metric('fps', f'{fps:.0f}' if fps else '', '' if fps else 'Needs the telemetry mod')
        ram = live.get('ram_mb')
        self.set_metric('memory', f'{ram / 1024:.1f} GB' if ram else '')
        cpu = live.get('cpu_percent')
        self.set_metric('cpu', '' if cpu is None else f'{cpu:.0f} %', '' if cpu is None else '100 % is one core')
        from core_bars import describe

        host = (getattr(self.manager, 'raw', None) or {}).get('cpu') or {}
        self.core_card.setVisible(bool(host))
        if host:
            self.core_total.setText(
                f'Everything on this PC uses {host["total"]:.0f} % of all cores. ' + describe(live, host)
            )
            self.core_total.setToolTip('Windows moves a server between cores. Choose fixed cores under Performance.')
            self.core_bars.show_load(host['cores'], live.get('cpu_allowed'))
        due = record.get('restart_due')
        self.set_metric(
            'restart',
            time.strftime('%H:%M', time.localtime(due)) if due else '',
            time.strftime('%d.%m', time.localtime(due)) if due else 'Set one under Automation',
            empty='None scheduled',
        )

    def set_metric(self, key, value, foot='', empty='No data'):
        shown, note = self.metrics[key]
        text = value or empty
        if shown.text() != text or shown.property('empty') != (not value):
            shown.setText(text)
            shown.setProperty('empty', not value)
            shown.style().unpolish(shown)
            shown.style().polish(shown)
        note.setText(foot)
        note.setVisible(bool(foot))

    def refresh_setup_checks(self):
        from setup_checks import setup_checks

        self.checks_due = time.monotonic() + 5
        checks = setup_checks(self.p)
        if checks == self.setup_shown:
            return
        self.setup_shown = checks
        while self.setup_rows.count():
            old = self.setup_rows.takeAt(0).widget()
            old.hide()  # deletion is deferred
            old.deleteLater()
        todo = sum(check.state == 'todo' for check in checks)
        self.setup_summary.setText(
            'Everything needed to run is in place.' if not todo else f'{todo} thing{"s" if todo > 1 else ""} to fix.'
        )
        colors = {'ok': theme.ACCENT, 'todo': theme.WARNING, 'optional': theme.STOPPED}
        states = {'ok': 'Ready', 'todo': 'Needs attention', 'optional': 'Optional'}
        for check in checks:
            w = QWidget()
            line = QHBoxLayout(w)
            line.setContentsMargins(0, 2, 0, 2)
            line.setSpacing(10)
            mark = QLabel()
            mark.setPixmap(icons.pixmap(check.state, colors[check.state]))
            mark.setToolTip(states[check.state])
            mark.setAccessibleName(states[check.state])
            line.addWidget(mark, 0, Qt.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(0)
            texts.addWidget(label(check.title))
            texts.addWidget(label(check.detail, 'muted'))
            line.addLayout(texts, 1)
            if check.state != 'ok':
                fix = button(
                    'Fix' if check.state == 'todo' else 'Set up',
                    lambda checked=False, page=check.page: self.go(page),
                    'link',
                )
                fix.setAccessibleName(fix.text() + ' ' + check.title)
                line.addWidget(fix, 0, Qt.AlignTop)
            self.setup_rows.addWidget(w)

    def render_overview(self):
        p = self.p
        text, color = self.server_state(p)
        running = self.manager.running(p)
        busy = p['id'] in self.manager.busy
        record = self.manager.launches.get(p['id'])
        self.server_status.setText(text)
        self.server_dot.setPixmap(icons.dot(QColor(color), 12))
        mods = sum(m.get('enabled', True) for m in p['mods'])
        facts = f'Port {p["port"]}, {mods} mod{"" if mods == 1 else "s"} enabled'
        self.launch_detail.setText(
            facts + ('\n' + describe(record) if record else '') + ('\n' + p['root'] if p['root'] else '')
        )
        self.start_btn.setVisible(not running)
        self.start_btn.setEnabled(not busy)
        for b in (*self.countdown_btns, self.connect_btn, self.stop_btn):
            b.setVisible(running)
        self.launch_log_btn.setVisible(bool(record))
        for b in self.maintenance_btns:
            b.setEnabled(not running and not busy)

        self.live_tiles.setVisible(running)
        if not running:
            self.core_card.hide()
        if running:
            self.render_live(self.live(p), record or {})
        if self.current_page == 'overview' and time.monotonic() >= getattr(self, 'checks_due', 0):
            self.refresh_setup_checks()

    def map_page(self):
        l = self.page('map')
        bar = QHBoxLayout()
        bar.addWidget(label('A working map for places, bases and zones.', 'muted'))
        bar.addStretch()
        bar.addWidget(button('Add map image', self.map_file))
        bar.addWidget(button('Reset view', lambda: self.map.reset_view()))
        l.addLayout(bar)
        split = QSplitter()
        self.map = MapView(self)
        split.addWidget(self.map)
        panel = QWidget()
        panel.setMinimumWidth(250)
        pl = QVBoxLayout(panel)
        pl.addWidget(label('Places on the map', 'eyebrow'))
        pl.addWidget(label('Scroll to zoom. Drag to pan. Double-click for a new marker.', 'muted'))
        self.marker_list = QTableWidget(0, 2)
        self.marker_list.setHorizontalHeaderLabels(['Place', 'X / Z'])
        self.marker_list.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.marker_list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.marker_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        pl.addWidget(self.marker_list)
        pl.addWidget(button('Remove selected marker', self.remove_marker))
        pl.addWidget(button('Export JSON', self.export_markers))
        split.addWidget(panel)
        split.setSizes([800, 280])
        l.addWidget(split, 1)
        l.addWidget(label('PLANNING MAP • No live player positions. Use a square map image, north up.', 'muted'))

    def map_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose map image', '', 'Images (*.png *.jpg *.jpeg *.webp)')
        if path:
            image = QPixmap(path)
            if image.isNull():
                return QMessageBox.warning(self, 'Map', 'Could not read the image.')
            if image.width() != image.height():
                return QMessageBox.warning(self, 'Map', 'Use a square map image for correct coordinates.')
            self.p['map_image'] = path
            self.manager.save()
            self.refresh_map()

    def add_marker(self, x, y):
        name, ok = QInputDialog.getText(self, 'New marker', 'Name of place / base / zone:')
        if ok and name.strip():
            self.p['markers'].append(
                dict(name=name.strip(), x=round(x * self.p['map_size'], 1), z=round((1 - y) * self.p['map_size'], 1))
            )
            self.manager.save()
            self.refresh_map()

    def remove_marker(self):
        i = self.marker_list.currentRow()
        if i >= 0:
            self.p['markers'].pop(i)
            self.manager.save()
            self.refresh_map()

    def export_markers(self):
        p, _ = QFileDialog.getSaveFileName(self, 'Export markers', 'markers.json', 'JSON (*.json)')
        if p:
            self.guard(lambda: Path(p).write_text(json.dumps(self.p['markers'], indent=2, ensure_ascii=False), 'utf-8'))

    def refresh_map(self):
        self.map.render_map()
        self.marker_list.setRowCount(len(self.p['markers']))
        for i, m in enumerate(self.p['markers']):
            for j, t in enumerate([m['name'], f"{m['x']:.0f} / {m['z']:.0f}"]):
                self.marker_list.setItem(i, j, QTableWidgetItem(t))

    def mods_page(self):
        l = self.page('mods')
        row = QHBoxLayout()
        self.mod_search = QLineEdit()
        self.mod_search.setPlaceholderText('Search mod name or Workshop ID…')
        self.mod_search.textChanged.connect(self.filter_mods)
        row.addWidget(self.mod_search)
        row.addWidget(button('Add mod', self.action(self.mod_add), 'primary'))
        l.addLayout(row)
        self.mods = QTableWidget(0, 5)
        self.mods.setHorizontalHeaderLabels(['Order', 'Mod folder', 'Workshop ID', 'Load mode', 'Status'])
        self.mods.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.mods.setAlternatingRowColors(True)
        self.mods.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mods.setSelectionMode(QAbstractItemView.SingleSelection)
        self.mods.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mods.verticalHeader().hide()
        l.addWidget(self.mods, 1)
        row = QHBoxLayout()
        for name, fn in [
            ('Move up', lambda: self.mod_move(-1)),
            ('Move down', lambda: self.mod_move(1)),
            ('Enable / disable', self.mod_toggle),
            ('Remove', self.mod_remove),
            ('Deploy downloaded mods', lambda: self.manager.job(self.p, self.manager.deploy)),
        ]:
            row.addWidget(button(name, self.action(fn)))
        l.addLayout(row)
        l.addWidget(
            label(
                'Mods load in this order. Check dependencies on Workshop. CF must come before mods that need CF.',
                'muted',
            )
        )

    def editable(self):
        if self.manager.running(self.p) or self.p['id'] in self.manager.busy:
            raise ValueError('Stop the server and wait until jobs finish first.')

    def mod_add(self):
        self.editable()
        name, ok = QInputDialog.getText(self, 'Add mod', 'Mod folder, e.g. @CF:')
        if not ok or not name.strip():
            return
        wid, ok = QInputDialog.getText(self, 'Workshop', 'Workshop ID, empty for local mods:')
        if not ok:
            return
        scope, ok = QInputDialog.getItem(
            self,
            'Load mode',
            'Mod type:',
            ['Mod (-mod)', 'Servermod (-serverMod)', 'Both (-mod + -serverMod)'],
            0,
            False,
        )
        if not ok:
            return
        mode = {'Mod (-mod)': 'client', 'Servermod (-serverMod)': 'server', 'Both (-mod + -serverMod)': 'both'}[scope]
        m = dict(folder=name.strip(), id=wid.strip(), enabled=True, server=mode == 'server', load_mode=mode)
        validate(dict(self.p, mods=self.p['mods'] + [m]))
        if any(x['folder'].casefold() == m['folder'].casefold() for x in self.p['mods']):
            raise ValueError('The mod folder already exists.')
        self.p['mods'].append(m)
        self.mod_save()

    def mod_index(self):
        i = self.mods.currentRow()
        if i < 0:
            raise ValueError('Select a mod first.')
        return i

    def mod_move(self, d):
        self.editable()
        i = self.mod_index()
        j = i + d
        if 0 <= j < len(self.p['mods']):
            self.p['mods'][i], self.p['mods'][j] = self.p['mods'][j], self.p['mods'][i]
            self.mod_save()
            self.mods.selectRow(j)

    def mod_toggle(self):
        self.editable()
        m = self.p['mods'][self.mod_index()]
        m['enabled'] = not m['enabled']
        self.mod_save()

    def mod_remove(self):
        self.editable()
        self.p['mods'].pop(self.mod_index())
        self.mod_save()

    def mod_save(self):
        self.manager.save()
        self.refresh_mods()

    def refresh_mods(self):
        self.mods.setRowCount(len(self.p['mods']))
        for i, m in enumerate(self.p['mods']):
            for j, t in enumerate(
                [
                    f'{i + 1:02d}',
                    m['folder'],
                    m['id'] or 'Local mod',
                    {'client': 'Mod', 'server': 'Servermod', 'both': 'Both'}[mod_load_mode(m)],
                    '● Enabled' if m['enabled'] else 'Inactive',
                ]
            ):
                self.mods.setItem(i, j, QTableWidgetItem(t))
            self.mods.item(i, 4).setForeground(QColor('#6ae1bd' if m['enabled'] else '#8192aa'))
        self.filter_mods()

    def filter_mods(self):
        text = self.mod_search.text().casefold()
        for i in range(self.mods.rowCount()):
            self.mods.setRowHidden(i, not any(text in self.mods.item(i, j).text().casefold() for j in [1, 2]))

    def logs_page(self):
        l = self.page('logs')
        row = QHBoxLayout()
        row.addWidget(button('Open log file', self.open_log))
        row.addWidget(button('Latest RPT', self.action(self.latest_log)))
        self.log_path = QLineEdit()
        self.log_path.setReadOnly(True)
        self.log_path.setPlaceholderText('No log selected')
        row.addWidget(self.log_path, 1)
        l.addLayout(row)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFont(QFont('Consolas', 11))
        self.log_text.setPlaceholderText('Choose a DayZ log. The last 100 KB refresh automatically.')
        l.addWidget(self.log_text, 1)

    def open_log(self):
        p, _ = QFileDialog.getOpenFileName(self, 'Open log', '', 'Logs (*.RPT *.rpt *.log *.ADM);;All files (*)')
        if p:
            self.log_path.setText(p)
            self.log_signature = None

    def latest_log(self):
        validate(self.p)
        files = list(local_path(self.p['root'], self.p['profiles']).glob('*.RPT'))
        if not files:
            raise ValueError('No RPT in the profile folder.')
        self.log_path.setText(str(max(files, key=lambda f: f.stat().st_mtime)))
        self.log_signature = None

    def config_page(self):
        l = self.page('config')
        row = QHBoxLayout()
        row.addWidget(button('Read from disk', self.action(self.read_config)))
        row.addWidget(button('Save with backup', self.action(self.save_config), 'primary'))
        row.addWidget(button('Steam query-port', self.action(self.edit_query_port)))
        row.addWidget(
            button(
                'Bohemia: configuration',
                lambda: QDesktopServices.openUrl(QUrl('https://community.bistudio.com/wiki/DayZ:Server_Configuration')),
            )
        )
        row.addStretch()
        l.addLayout(row)
        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont('Consolas', 12))
        self.editor.setPlaceholderText('Choose a server folder in Settings to edit the server configuration.')
        l.addWidget(self.editor, 1)
        l.addWidget(
            label(
                'Existing configuration is backed up before saving. Restart required for changes to take effect.',
                'muted',
            )
        )

    def edit_query_port(self):
        from windows_firewall import set_query_port

        port, ok = QInputDialog.getInt(
            self,
            'Steam query-port',
            'UDP port for the Steam server browser. Save the configuration afterward.',
            int(self.p['port']) + 3,
            1,
            65535,
        )
        if ok:
            self.editor.setPlainText(set_query_port(self.editor.toPlainText(), port))

    def read_config(self):
        self.editor.clear()
        self.config_source = None
        if self.p['root']:
            path = local_path(self.p['root'], self.p['config'])
            self.config_source = path.read_text('utf-8') if path.exists() else None
            self.editor.setPlainText(
                self.config_source
                or 'hostname = "ServerLab DayZ";\nmaxPlayers = 40;\nverifySignatures = 2;\nforceSameBuild = 1;\nclass Missions { class DayZ { template = "dayzOffline.chernarusplus"; }; };\n'
            )

    def save_config(self):
        self.editable()
        validate(self.p)
        path = local_path(self.p['root'], self.p['config'])
        current = path.read_text('utf-8') if path.exists() else None
        if current != self.config_source:
            raise ValueError('The file was changed externally. Read from disk first.')
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + '.' + uuid.uuid4().hex[:8] + '.bak'))
        path.write_text(self.editor.toPlainText(), 'utf-8')
        self.read_config()
        self.events.put('Configuration saved.')

    def backups_page(self):
        l = self.page('backups')
        f, c = card('Backups', 'Back up server data before changing setup or mods. The server must be stopped.')
        row = QHBoxLayout()
        row.addWidget(
            button('Create backup', self.action(lambda: self.manager.job(self.p, self.manager.backup)), 'primary')
        )
        row.addWidget(button('Open backup folder', self.open_backups))
        row.addWidget(button('Refresh list', self.refresh_backups))
        row.addStretch()
        c.addLayout(row)
        l.addWidget(f)
        self.backups = QTableWidget(0, 3)
        self.backups.setHorizontalHeaderLabels(['Archive', 'Size', 'Created'])
        self.backups.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.backups.setEditTriggers(QAbstractItemView.NoEditTriggers)
        l.addWidget(self.backups, 1)
        l.addWidget(
            label(
                'Includes configuration, profiles, mpmissions and battleye. Restore manually while the server is stopped. Archives may contain passwords and player data.',
                'muted',
            )
        )

    def open_backups(self):
        p = self.manager.home / 'backups' / self.p['id']
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def refresh_backups(self):
        files = sorted((self.manager.home / 'backups' / self.p['id']).glob('*.zip'), reverse=True)
        self.backups.setRowCount(len(files))
        for i, p in enumerate(files):
            for j, t in enumerate(
                [
                    p.name,
                    f'{p.stat().st_size / 1024 / 1024:.2f} MB',
                    time.strftime('%d.%m.%Y %H:%M', time.localtime(p.stat().st_mtime)),
                ]
            ):
                self.backups.setItem(i, j, QTableWidgetItem(t))

    def automation_page(self):
        l = self.page('automation')
        f, c = card('Automatic maintenance', 'Update server files and download active Workshop mods on a schedule.')
        self.auto = QCheckBox('Enable automatic SteamCMD jobs while the server is stopped')
        c.addWidget(self.auto)
        self.interval = QLineEdit()
        self.interval.setPlaceholderText('60')
        c.addWidget(label('Interval in minutes (minimum 5)', 'muted'))
        c.addWidget(self.interval)
        c.addWidget(button('Save automation', self.action(self.save_automation), 'primary'))
        l.addWidget(f)
        f, c = card('How it works')
        c.addWidget(
            label(
                '• The panel must stay open.\n• Running server processes are not stopped automatically.\n• Steam Guard is entered in the SteamCMD Console.\n• Workshop mods are installed after confirmed download.\n• The server is not started automatically after an update.',
                'muted',
            )
        )
        l.addWidget(f)
        l.addStretch()

    def save_automation(self):
        self.editable()
        n = int(self.interval.text())
        if n < 5:
            raise ValueError('At least 5 minutes.')
        self.p.update(auto_update=self.auto.isChecked(), update_minutes=n)
        self.manager.save()
        self.deadlines.pop(self.p['id'], None)
        self.events.put('Automation saved.')

    def settings_page(self):
        l = self.page('settings')
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        form = QFormLayout(content)
        form.setSpacing(15)
        self.fields = {}
        for key, title in [
            ('name', 'Profile name'),
            ('root', 'DayZ server folder'),
            ('steamcmd', 'SteamCMD executable'),
            ('steam_user', 'Steam username'),
            ('workshop', 'Workshop content/221100'),
            ('config', 'Config, relative path'),
            ('profiles', 'Profiles, relative path'),
            ('port', 'Game port'),
            ('map_size', 'Map size in meters'),
        ]:
            row = QWidget()
            r = QHBoxLayout(row)
            r.setContentsMargins(0, 0, 0, 0)
            v = QLineEdit()
            self.fields[key] = v
            r.addWidget(v)
            if key in ['root', 'steamcmd', 'workshop']:
                r.addWidget(button('Browse…', lambda checked=False, k=key: self.browse(k)))
            form.addRow(title, row)
        self.extra_start_args = QLineEdit()
        form.addRow('Extra launch options', self.extra_start_args)
        self.firewall_auto = QCheckBox('Automatically create Windows Firewall rules on server startup')
        form.addRow('', self.firewall_auto)
        self.local_test = QCheckBox('Local test — start without requiring Steam Query')
        form.addRow('', self.local_test)
        form.addRow(
            '',
            label(
                'Skips query-port requirements and query monitoring. Connect directly to the game port. This does not block network access.',
                'muted',
            ),
        )
        form.addRow('', button('Save server settings', self.action(self.save_settings), 'primary'))
        scroll.setWidget(content)
        l.addWidget(scroll, 1)
        l.addWidget(
            label(
                'Steam passwords are not stored by the panel. Local test only affects Steam Query requirements and monitoring.',
                'muted',
            )
        )

    def browse(self, k):
        p = (
            QFileDialog.getOpenFileName(self, 'Choose SteamCMD', '', 'Program (*.exe)')[0]
            if k == 'steamcmd'
            else QFileDialog.getExistingDirectory(self, 'Choose folder')
        )
        if p:
            self.fields[k].setText(p)

    def save_settings(self):
        self.editable()
        candidate = dict(self.p)
        for k, v in self.fields.items():
            candidate[k] = v.text().strip()
        for k in ['port', 'map_size']:
            candidate[k] = int(candidate[k])
        from batch_import import tokenize

        candidate['extra_args'] = [value for value, _ in tokenize(self.extra_start_args.text())]
        candidate['auto_firewall'] = self.firewall_auto.isChecked()
        candidate['query_enabled'] = not self.local_test.isChecked()
        validate(candidate)
        self.p.update(candidate)
        self.manager.save()
        self.load()
        self.events.put('Server settings saved.')

    def load(self):
        self.sync_server_tabs()
        for k, v in self.fields.items():
            v.setText(str(self.p[k]))
        self.extra_start_args.setText(subprocess.list2cmdline(self.p.get('extra_args', [])))
        self.firewall_auto.setChecked(self.p.get('auto_firewall', True))
        self.local_test.setChecked(not self.p.get('query_enabled', True))
        self.auto.setChecked(self.p['auto_update'])
        self.interval.setText(str(self.p['update_minutes']))
        self.refresh_mods()
        self.refresh_map()
        self.guard(self.read_config)
        self.refresh_backups()
        self.refresh_setup_checks()
        self.tick()

    def select(self, i):
        if i < 0:
            return
        self.p = self.manager.state['servers'][i]
        self.load()

    def new_server(self):
        self.p = self.manager.add()
        self.load()
        self.go('setup' if 'setup' in self.pages else 'settings')

    def stop(self):
        if (
            QMessageBox.question(
                self,
                'Force stop',
                'This can lose unsaved game data. Prefer DayZ graceful shutdown when possible. Terminate the process?',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.guard(lambda: self.manager.force_stop(self.p))

    def connect_local(self):
        from client_launch_ui import connect_local

        connect_local(self)

    def show_launch_log(self):
        record = self.manager.launches.get(self.p['id'])
        if not record:
            raise ValueError('Start the server first to locate logs from this specific launch.')
        paths = current_logs(record)
        if not paths:
            raise ValueError(
                'No new RPT/error log from this launch yet. Check the separate server window or open the log folder: '
                + record['profiles']
            )
        path = next((p for p in paths if p.suffix.lower() == '.rpt'), paths[0])
        self.log_path.setText(str(path))
        self.log_signature = None
        self.go('logs')

    def tick(self):
        exits = self.manager.poll_processes()
        for event in exits:
            if event['profile_id'] == self.p['id'] and event['logs']:
                self.log_path.setText(next((p for p in event['logs'] if p.lower().endswith('.rpt')), event['logs'][0]))
                self.log_signature = None
        while not self.events.empty():
            self.activity.appendPlainText(time.strftime('%H:%M:%S') + '   ' + self.events.get())
        self.sync_server_tabs()
        self.render_overview()
        count = len(self.manager.state['servers'])
        self.all_servers.setVisible(count > 1)
        self.all_servers.setRowCount(count)
        header = self.all_servers.horizontalHeader().sizeHint().height()
        self.all_servers.setFixedHeight(header + 32 * min(count, 6) + 4)
        for row, p in enumerate(self.manager.state['servers']):
            status = self.server_state(p)[0]
            query = 'Not configured'
            try:
                from windows_firewall import mask_config
                import re

                text = mask_config(local_path(p['root'], p['config']).read_text('utf-8-sig'))
                values = re.findall(r'\bsteamQueryPort\s*=\s*(\d+)\s*;', text, re.I)
                if len(values) == 1:
                    query = values[0]
                if not p.get('query_enabled', True):
                    query = 'Local test / no check'
            except (OSError, ValueError):
                pass
            for col, value in enumerate([p['name'], status, str(p['port']), query, p['root']]):
                self.all_servers.setItem(row, col, QTableWidgetItem(value))
        for p in self.manager.state['servers']:
            if p['auto_update'] and not getattr(self, 'operations_ready', False):
                due = self.deadlines.setdefault(p['id'], time.monotonic() + p['update_minutes'] * 60)
                if time.monotonic() >= due:
                    self.deadlines[p['id']] = time.monotonic() + p['update_minutes'] * 60
                    if not self.manager.running(p) and p['id'] not in self.manager.busy:
                        try:
                            self.update_server(p)
                        except Exception as e:
                            self.events.put(str(e))
            else:
                self.deadlines.pop(p['id'], None)
        path = Path(self.log_path.text())
        try:
            if path.is_file():
                st = path.stat()
                sig = (str(path), st.st_size, st.st_mtime_ns)
                if sig != self.log_signature:
                    with path.open('rb') as f:
                        f.seek(max(0, st.st_size - 100000))
                        text = f.read().decode('utf-8', errors='replace')
                    self.log_text.setPlainText(text)
                    self.log_text.verticalScrollBar().setValue(self.log_text.verticalScrollBar().maximum())
                    self.log_signature = sig
        except OSError:
            pass

    def closeEvent(self, event):
        if self.manager.busy:
            QMessageBox.information(self, 'Job in progress', 'Wait until the update or backup finishes.')
            event.ignore()
            return
        if any(self.manager.running(p) for p in self.manager.state['servers']):
            if (
                QMessageBox.question(
                    self,
                    'Exit the panel?',
                    'Server processes keep running. The panel reconnects to verified server processes on the next launch. Automation requires the panel to be running. Exit?',
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                event.ignore()
                return
        from process_registry import save_processes

        save_processes(self.manager)
        self.manager.save()
        event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    apply_theme(app)
    window = Studio()
    window.show()
    sys.exit(app.exec())
