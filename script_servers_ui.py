"""Start, stop and follow the test servers that have their own scripts."""

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import QMessageBox, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

import script_servers as servers
from desktop import button, button_row, card, label

STATES = dict(stopped='Stopped', starting='Starting …', ready='Ready to join')


class ScriptServersPage(QScrollArea):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.setWidgetResizable(True)
        self.body = QWidget()
        layout = QVBoxLayout(self.body)
        self.setWidget(self.body)
        self.entries, problem = servers.read_list(studio.manager.home)
        self.rows = []
        for entry in self.entries:
            box, c = card(entry['name'], entry.get('description'))
            state = label('', 'eyebrow')
            detail = label('', 'muted')
            start = button('Start', self.call(self.start, entry), 'primary', 'start')
            stop = button('Stop', self.call(self.stop, entry), 'danger', 'stop')
            log = button('Open log', self.call(self.open_log, entry))
            text = QPlainTextEdit()
            text.setReadOnly(True)
            text.setFont(QFont('Consolas', 9))
            text.setMinimumHeight(170)
            text.setPlaceholderText('The newest script log appears here while the server runs.')
            for part in (state, detail):
                c.addWidget(part)
            c.addLayout(button_row(start, stop, log))
            c.addWidget(text)
            layout.addWidget(box)
            self.rows.append(dict(entry=entry, state=state, detail=detail, start=start, stop=stop, log=log, text=text))
        if problem or not self.entries:
            layout.addWidget(label(problem or 'No test servers are set up on this PC.', 'muted'))
        layout.addStretch()
        self.current = {}
        self.launched = {}
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.refresh)
        for row in self.rows:
            self.show_status(row, dict(state='stopped', memory=0, minutes=0, errors=[], log='', tail=''))

    def call(self, fn, entry):
        return lambda: self.studio.guard(lambda: fn(entry))

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        QTimer.singleShot(0, self.refresh)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()

    def start(self, entry):
        self.launched[entry['name']] = servers.start(self.studio.manager.home, entry)
        servers.start_helper(entry)
        self.studio.events.put(entry['name'] + ': starting.')
        self.refresh()

    def stop(self, entry):
        if (
            QMessageBox.question(
                self,
                'Stop test server',
                'Stop ' + entry['name'] + '? Close the game first. Players on the server are disconnected.',
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        servers.stop(entry)
        self.studio.events.put(entry['name'] + ': asked to close.')

    def open_log(self, entry):
        path = self.current.get(entry['name'], {}).get('log')
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def refresh(self):
        for row in self.rows:
            self.show_status(row, servers.status(self.studio.manager.home, row['entry']))

    def show_status(self, row, now):
        name = row['entry']['name']
        self.current[name] = now
        script = self.launched.get(name)
        waiting = now['state'] == 'stopped' and script is not None and script.poll() is None
        row['state'].setText(STATES['starting' if waiting else now['state']])
        parts = []
        if now['state'] != 'stopped':
            parts.append(f'{now["minutes"]} min • {now["memory"]:.1f} GB memory • port {row["entry"]["port"]}')
            if now['errors']:
                parts.append(f'{len(now["errors"])} script error(s), first: {now["errors"][0]}')
        elif now['tail'] and not waiting:
            parts.append('Last start message is shown below.')
        row['detail'].setText('\n'.join(parts))
        row['detail'].setVisible(bool(parts))
        row['start'].setVisible(now['state'] == 'stopped' and not waiting)
        row['stop'].setVisible(now['state'] != 'stopped')
        row['log'].setVisible(bool(now['log']))
        if row['text'].toPlainText() != now['tail']:
            row['text'].setPlainText(now['tail'])
            bar = row['text'].verticalScrollBar()
            bar.setValue(bar.maximum())
