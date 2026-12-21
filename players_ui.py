"""Players & bans: the player log from RCon, and ServerLab's ban list for every server."""

import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop import button, card, label


def when(ts):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(ts)) if ts else ''


def hours(seconds):
    seconds = int(seconds or 0)
    return f'{seconds // 3600} h {seconds % 3600 // 60:02d} min'


def table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setStretchLastSection(True)
    t.setMinimumHeight(220)
    return t


def fill(t, rows):
    t.setRowCount(len(rows))
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            t.setItem(r, c, QTableWidgetItem(str(value)))
    t.resizeColumnsToContents()


class PlayersPage(QScrollArea):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.found = []
        self.ban_rows = []
        self.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        self.setWidget(body)

        box, c = card(
            'Player log',
            'Reads the RCon player list every minute while this server runs: who joined and left, time played, '
            'names and addresses over time. It needs RCon (see RCon & players).',
        )
        self.enabled = QCheckBox('Log players on this server')
        self.enabled.toggled.connect(lambda on: studio.guard(lambda: self.save_enabled(on)))
        c.addWidget(self.enabled)
        c.addWidget(
            label(
                'Names, BattlEye GUIDs and IP addresses are personal data. They stay in players.sqlite on this PC, '
                'are never sent anywhere, and history older than 180 days is deleted. Players with an active ban '
                'are kept.',
                'muted',
            )
        )
        layout.addWidget(box)

        box, c = card(
            'Online now',
            'Everyone on this server right now, from RCon. Where they are and their health come from the ServerLab '
            'server mod when it is installed. Refreshes every 15 seconds while this page is open.',
        )
        self.online = table(['#', 'Name', 'Ping', 'Where', 'Health', 'IP', 'GUID'])
        self.online_rows = []
        c.addWidget(self.online)
        self.online_note = label('', 'muted')
        c.addWidget(self.online_note)
        c.addLayout(
            self.buttons(
                ('Refresh', self.refresh_online),
                ('Kick…', self.kick_online),
                ('Ban…', self.ban_online),
                ('Show in player log', self.show_online_in_log),
            )
        )
        layout.addWidget(box)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(15000)

        box, c = card('Players', 'Search by name, BattlEye GUID, Steam ID (17 digits) or IP address.')
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText('Name, GUID, Steam ID or IP. Empty: latest players')
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        row.addWidget(button('Search', self.search, 'primary'))
        c.addLayout(row)
        self.players = table(['Name', 'Online', 'Banned', 'Last seen', 'First seen', 'Time played', 'Sessions', 'GUID'])
        self.players.itemSelectionChanged.connect(self.show_player)
        c.addWidget(self.players)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText('Choose a player to see names, addresses, sessions and earlier bans.')
        self.detail.setMinimumHeight(180)
        c.addWidget(self.detail)
        c.addLayout(self.buttons(('Ban this player…', self.ban_selected_player)))
        layout.addWidget(box)

        box, c = card(
            'Bans',
            'ServerLab writes these to BattlEye bans.txt (GUID and IP) and DayZ ban.txt (player ID). A Steam ID '
            'bans both. Running servers reload the list and lose banned players at once; stopped servers use it at '
            'the next start. Lines made by other tools stay untouched.',
        )
        self.removed = QCheckBox('Show removed and expired bans')
        self.removed.toggled.connect(self.refresh_bans)
        c.addWidget(self.removed)
        self.bans = table(['#', 'Type', 'Value', 'Name', 'Reason', 'Expires', 'Servers', 'By', 'Created', 'Removed'])
        c.addWidget(self.bans)
        c.addLayout(
            self.buttons(
                ('Add ban…', self.add_ban),
                ('Remove selected', self.remove_ban),
                ('Apply to servers now', lambda: self.job('ban_sync', {}, self.done)),
            )
        )
        c.addLayout(
            self.buttons(
                ('Import list…', self.import_list),
                ('Read bans from this server', lambda: self.job('ban_read_server', {}, self.done)),
                ('Export list…', self.export_list),
            )
        )
        self.result = label('', 'muted')
        c.addWidget(self.result)
        layout.addWidget(box)
        layout.addStretch(1)
        self.load()

    def buttons(self, *items):
        row = QHBoxLayout()
        for text, fn in items:
            row.addWidget(button(text, lambda checked=False, f=fn: self.studio.guard(f)))
        row.addStretch(1)
        return row

    def job(self, action, data, done):
        studio = self.studio
        p = studio.p
        studio.run_task(
            lambda: studio.manager.wait_job(studio.manager.enqueue(action, p, data), timeout=90),
            done,
            description='Players & bans',
        )

    # ------------------------------------------------------------ online now

    def tick(self):
        if self.isVisible() and not getattr(self, 'busy_online', False):
            self.refresh_online()

    def refresh_online(self):
        self.busy_online = True

        studio = self.studio
        p = studio.p

        def fetch():
            # A refresh that fails (RCon down, server starting) shows as a line, never as a dialog.
            try:
                return studio.manager.wait_job(studio.manager.enqueue('players_online', p, {}), timeout=30)
            except Exception as error:
                return dict(error=str(error))

        def done(rows):
            self.busy_online = False
            if isinstance(rows, dict):
                self.online_note.setText('Could not read players: ' + rows['error'])
            else:
                self.show_online(rows)

        studio.run_task(fetch, done, description='Players online')

    def show_online(self, rows):
        self.online_rows = rows or []
        fill(
            self.online,
            [
                (
                    r['slot'],
                    r['name'],
                    r['ping'],
                    r['where'],
                    '' if r['health'] is None else r['health'],
                    r['ip'],
                    r['guid'],
                )
                for r in self.online_rows
            ],
        )
        count = len(self.online_rows)
        self.online_note.setText(
            f'{count} player{"" if count == 1 else "s"} online, {time.strftime("%H:%M:%S")}.'
            if count or self.studio.manager.running(self.studio.p)
            else 'The server is not running.'
        )

    def selected_online(self):
        row = self.online.currentRow()
        if not 0 <= row < len(self.online_rows):
            raise ValueError('Choose a player in Online now first.')
        return self.online_rows[row]

    def kick_online(self):
        r = self.selected_online()
        reason, ok = QInputDialog.getText(
            self, 'Kick ' + r['name'], 'Reason (the player sees it):', text='Kicked by admin'
        )
        if ok:
            self.job('kick', {'player': r['slot'], 'reason': reason or 'Kicked by admin'}, self.after_online)

    def ban_online(self):
        r = self.selected_online()
        self.add_ban(r['guid'], r['name'])

    def show_online_in_log(self):
        r = self.selected_online()
        self.query.setText(r['guid'])
        self.search()

    def after_online(self, text):
        self.result.setText(str(text))
        self.refresh_online()

    def load(self):
        self.enabled.blockSignals(True)
        self.enabled.setChecked(bool(self.studio.p.get('player_log')))
        self.enabled.blockSignals(False)
        self.search()
        self.refresh_bans()
        self.refresh_online()

    def save_enabled(self, on):
        self.studio.p['player_log'] = bool(on)
        self.studio.manager.save()
        self.result.setText('Player log ' + ('on' if on else 'off') + ' for ' + self.studio.p['name'] + '.')

    # ------------------------------------------------------------ players

    def search(self):
        self.job('players_search', {'text': self.query.text().strip()}, self.show_players)

    def show_players(self, rows):
        self.found = rows or []
        fill(
            self.players,
            [
                (
                    p['name'],
                    'yes' if p['online'] else '',
                    'yes' if p['banned'] else '',
                    when(p['last']),
                    when(p['first']),
                    hours(p['seconds']),
                    p['sessions'],
                    p['guid'],
                )
                for p in self.found
            ],
        )

    def selected_player(self):
        row = self.players.currentRow()
        return self.found[row] if 0 <= row < len(self.found) else None

    def show_player(self):
        p = self.selected_player()
        if p:
            self.job('player_detail', {'guid': p['guid']}, self.render_player)

    def render_player(self, d):
        lines = [
            f'{d["name"]}   GUID {d["guid"]}',
            f'First seen {when(d["first"])}, last seen {when(d["last"])}, '
            f'{hours(d["seconds"])} in {d["sessions_count"]} sessions',
            '',
            'Names:',
            *[f'  {n["name"]}   {when(n["first"])} – {when(n["last"])}' for n in d['names']],
            'Addresses:',
            *[f'  {a["ip"]}   {when(a["first"])} – {when(a["last"])}' for a in d['addresses']],
        ]
        if d['same_address']:
            lines += [
                'Others seen on the same addresses:',
                *[f'  {x["name"]}   {x["guid"]}' for x in d['same_address']],
            ]
        lines += ['Bans:'] + (
            [
                f'  #{b["id"]} {b["kind"]} {b["value"]}: {b["reason"]}, {when(b["created"])}'
                + (f', removed {when(b["removed"])} ({b["removed_by"]})' if b['removed'] else ', active')
                for b in d['bans']
            ]
            or ['  none']
        )
        lines += ['Sessions:'] + [
            f'  {when(s["start"])} – {"online" if s["online"] else when(s["end"])}   {s["name"]}   {s["ip"]}'
            for s in d['sessions']
        ]
        self.detail.setPlainText('\n'.join(lines))

    def ban_selected_player(self):
        p = self.selected_player()
        if not p:
            raise ValueError('Choose a player in the list first.')
        self.add_ban(p['guid'], p['name'])

    # ------------------------------------------------------------ bans

    def refresh_bans(self):
        self.job('ban_list', {'include_removed': self.removed.isChecked()}, self.show_bans)

    def show_bans(self, rows):
        names = {p['id']: p['name'] for p in self.studio.manager.state['servers']}
        self.ban_rows = rows or []
        fill(
            self.bans,
            [
                (
                    b['id'],
                    b['kind'],
                    b['value'],
                    b['name'],
                    b['reason'],
                    when(b['expires']) or 'never',
                    'all' if b['servers'] == '*' else ', '.join(names.get(s, s) for s in b['servers']),
                    b['by'],
                    when(b['created']),
                    when(b['removed']),
                )
                for b in self.ban_rows
            ],
        )

    def scope(self):
        answer = QMessageBox.question(
            self,
            'Which servers',
            'Ban on all servers?\n\nNo: only on ' + self.studio.p['name'] + '.',
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
        )
        if answer == QMessageBox.Cancel:
            return None
        return '*' if answer == QMessageBox.Yes else [self.studio.p['id']]

    def add_ban(self, value='', name=''):
        if not value:
            value, ok = QInputDialog.getText(self, 'Add ban', 'Steam ID, BattlEye GUID, DayZ player ID or IP address:')
            if not ok or not value.strip():
                return
        reason, ok = QInputDialog.getText(self, 'Add ban', 'Reason (players see it when kicked):')
        if not ok:
            return
        minutes, ok = QInputDialog.getInt(self, 'Add ban', 'Minutes (0 = permanent):', 0, 0, 100000000)
        if not ok:
            return
        servers = self.scope()
        if servers is None:
            return
        data = dict(value=value.strip(), reason=reason, minutes=minutes, servers=servers, name=name)
        self.job('ban_add', data, self.done)

    def remove_ban(self):
        row = self.bans.currentRow()
        if not 0 <= row < len(self.ban_rows) or self.ban_rows[row]['removed']:
            raise ValueError('Choose an active ban in the list first.')
        b = self.ban_rows[row]
        if QMessageBox.question(self, 'Remove ban', f'Remove ban #{b["id"]} ({b["value"]})?') == QMessageBox.Yes:
            self.job('ban_remove', {'ban': b['id']}, self.done)

    def import_list(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Import ban list', '', 'Ban lists (*.txt *.json);;All files (*)')
        if not path:
            return
        text = Path(path).read_text('utf-8-sig', 'replace')
        if path.lower().endswith('.json'):
            import json

            data = json.loads(text)
            text = '\n'.join(
                f'{b["value"]} {int(b["expires"]) if b.get("expires") else -1} {b.get("reason", "")}'
                for b in data.get('bans', [])
            )
        servers = self.scope()
        if servers is not None:
            self.job('ban_import', {'text': text, 'servers': servers}, self.done)

    def export_list(self):
        form, ok = QInputDialog.getItem(
            self,
            'Export ban list',
            'Format:',
            ['ServerLab (JSON)', 'BattlEye bans.txt', 'DayZ ban.txt'],
            0,
            False,
        )
        if not ok:
            return
        key = {'ServerLab (JSON)': 'json', 'BattlEye bans.txt': 'battleye', 'DayZ ban.txt': 'dayz'}[form]
        name = {'json': 'serverlab-bans.json', 'battleye': 'bans.txt', 'dayz': 'ban.txt'}[key]
        path, _ = QFileDialog.getSaveFileName(self, 'Export ban list', name)
        if path:
            self.job('ban_export', {'format': key}, lambda text: self.saved(path, text))

    def saved(self, path, text):
        Path(path).write_text(text, 'utf-8', newline='\n')
        self.result.setText('Exported to ' + path)

    def done(self, text):
        self.result.setText(str(text))
        self.refresh_bans()
        self.search()
