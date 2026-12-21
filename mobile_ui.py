"""Local owner controls for opt-in Android pairing and gateway configuration."""

import json
import shutil
import sys
import time
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QCheckBox,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QDialog,
    QFileDialog,
    QPlainTextEdit,
    QMessageBox,
    QApplication,
)
from desktop import label, button, card


class MobilePage(QScrollArea):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.busy = False
        self.devices = []
        self.setWidgetResizable(True)
        body = QWidget()
        self.setWidget(body)
        layout = QVBoxLayout(body)
        box, c = card(
            'Phone connection', 'Direct HTTPS connection to this background agent. No cloud account is required.'
        )
        self.enabled = QCheckBox('Enable mobile HTTPS gateway')
        c.addWidget(self.enabled)
        form = QFormLayout()
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(8788)
        form.addRow('Dedicated TCP port', self.port)
        self.url = QLineEdit()
        self.url.setPlaceholderText('https://your-hostname-or-ip:8788')
        form.addRow('Phone connection address', self.url)
        c.addLayout(form)
        self.firewall = QCheckBox('Automatically manage this installation’s Windows Firewall rule')
        self.firewall.setChecked(True)
        c.addWidget(self.firewall)
        c.addWidget(
            label(
                'For internet access, forward this TCP port in the router to this Windows machine. ISP carrier-grade NAT may require a VPN or relay. No UPnP router changes are made. Pairing pins the server certificate; do not expose the local owner API or RCon.',
                'muted',
            )
        )
        row = QHBoxLayout()
        row.addWidget(button('Save / apply gateway', lambda: studio.guard(self.save), 'primary'))
        row.addWidget(button('Refresh status', self.refresh))
        c.addLayout(row)
        self.status = label('Loading mobile gateway status…', 'muted')
        c.addWidget(self.status)
        self.pin = QLineEdit()
        self.pin.setReadOnly(True)
        form.addRow('Certificate SHA-256', self.pin)
        layout.addWidget(box)
        box, c = card(
            'Pair a phone',
            'Create a one-use QR invitation valid for five minutes. Select exactly which servers and actions the phone may access.',
        )
        self.server_choices = QVBoxLayout()
        c.addLayout(self.server_choices)
        self.control = QCheckBox('Allow start, graceful stop, restart and cancel countdown')
        self.message = QCheckBox('Allow server messages')
        c.addWidget(self.control)
        c.addWidget(self.message)
        c.addWidget(button('Create pairing QR code', lambda: studio.guard(self.pair), 'primary'))
        c.addWidget(
            label(
                'Read access is always included. Device access expires after 90 days and can be revoked below. Restart/stop use an announced countdown; no force-stop or arbitrary console commands are exposed.',
                'muted',
            )
        )
        layout.addWidget(box)
        box, c = card(
            'Connect an AI assistant',
            'Let an assistant on this or another machine look after the servers selected above. It can read status, mods, crash files and logs. It never changes files or settings, and never talks to players.',
        )
        self.assistant_control = QCheckBox('Also let it start, stop and restart these servers')
        c.addWidget(self.assistant_control)
        self.assistant_players = QCheckBox('Also let it see where players are, follow them and see what they did')
        c.addWidget(self.assistant_players)
        self.assistant_admin = QCheckBox(
            'Also let it act as in-game admin: time, weather, spawn, horde, teleport, heal, message, kick and ban'
        )
        self.assistant_admin.setEnabled(False)
        self.assistant_players.toggled.connect(self.assistant_admin.setEnabled)
        self.assistant_players.toggled.connect(lambda on: on or self.assistant_admin.setChecked(False))
        c.addWidget(self.assistant_admin)
        c.addWidget(
            label(
                'The assistant is told to ask you before every start, stop, restart and admin action. '
                'In-game admin needs commands allowed in the server mod. Stop and restart always '
                'use an announced countdown. Leave this off for read only.',
                'muted',
            )
        )
        row = QHBoxLayout()
        row.addWidget(button('Save connector file…', lambda: studio.guard(self.save_connector)))
        row.addWidget(button('Create assistant invitation', lambda: studio.guard(self.pair_assistant), 'primary'))
        c.addLayout(row)
        c.addWidget(
            label(
                'Logs can contain player names and chat, which the assistant and its AI provider will see. Addresses and player IDs are masked. Access expires after 90 days and can be revoked below.',
                'muted',
            )
        )
        layout.addWidget(box)
        box, c = card(
            'Paired devices', 'Removing a device blocks future API requests. Already accepted server jobs may finish.'
        )
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Device', 'Permissions', 'Servers', 'Expires'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setMinimumHeight(180)
        c.addWidget(self.table)
        c.addWidget(button('Revoke selected device', lambda: studio.guard(self.revoke), 'danger'))
        layout.addWidget(box)
        layout.addStretch()
        self.boxes = {}
        self.populate_servers()
        QTimer.singleShot(400, self.refresh)

    def populate_servers(self):
        while self.server_choices.count():
            item = self.server_choices.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.boxes = {}
        for p in self.studio.manager.state['servers']:
            b = QCheckBox(p['name'])
            b.setChecked(p['id'] == self.studio.p['id'])
            self.boxes[p['id']] = b
            self.server_choices.addWidget(b)

    def call(self, method, params, done, timeout=15):
        if self.busy:
            return
        self.busy = True
        before = set(self.studio.tasks)
        self.studio.run_task(
            lambda: self.studio.manager.client.call(method, params, timeout=timeout), done, description='Mobile access'
        )
        for task in self.studio.tasks - before:
            task.finished.connect(lambda: setattr(self, 'busy', False))

    def refresh(self):
        self.call('mobile_status', {}, self.render)

    def render(self, data):
        s = data['settings']
        self.enabled.setChecked(s['enabled'])
        self.port.setValue(s['port'])
        self.url.setText(s['public_url'])
        self.firewall.setChecked(s['auto_firewall'])
        pin = data['fingerprint']  # grouped like on the phone, so the two are easy to compare
        self.pin.setText(' '.join(pin[i : i + 4] for i in range(0, len(pin), 4)))
        self.status.setText(
            ('Listening on TCP ' + str(s['port']) if data['listening'] else 'Not listening')
            + (' • ' + data['error'] if data['error'] else '')
        )
        self.devices = data['devices']
        names = {p['id']: p['name'] for p in self.studio.manager.state['servers']}
        self.table.setRowCount(len(self.devices))
        self.populate_servers()
        for row, d in enumerate(self.devices):
            for col, value in enumerate(
                [
                    d['name'],
                    ', '.join(d['scopes']),
                    ', '.join(names.get(k, k) for k in d['servers']),
                    time.strftime('%Y-%m-%d', time.localtime(d['expires'])),
                ]
            ):
                self.table.setItem(row, col, QTableWidgetItem(value))

    def save(self):
        params = dict(
            enabled=self.enabled.isChecked(),
            port=self.port.value(),
            public_url=self.url.text(),
            auto_firewall=self.firewall.isChecked(),
        )
        self.call('mobile_configure', params, self.render, 150)

    def pair(self):
        params = dict(
            servers=[key for key, b in self.boxes.items() if b.isChecked()],
            scopes=['read']
            + (['control'] if self.control.isChecked() else [])
            + (['message'] if self.message.isChecked() else []),
        )
        self.call('mobile_pair', params, self.show_pair)

    def save_connector(self):
        source = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'serverlab_mcp.py'
        target, _ = QFileDialog.getSaveFileName(self, 'Save connector file', 'serverlab_mcp.py', 'Python (*.py)')
        if target:
            shutil.copyfile(source, target)
            self.status.setText('Connector file saved. Copy it to the machine where the assistant runs.')

    def pair_assistant(self):
        servers = [key for key, b in self.boxes.items() if b.isChecked()]
        scopes = ['read', 'monitor'] + (['control'] if self.assistant_control.isChecked() else [])
        scopes += ['players'] if self.assistant_players.isChecked() else []
        scopes += ['admin'] if self.assistant_admin.isChecked() else []
        self.call('mobile_pair', dict(servers=servers, scopes=scopes), self.show_assistant)

    def show_assistant(self, data):
        from serverlab_mcp import invitation_text

        raw = invitation_text(data)
        d = QDialog(self)
        d.setWindowTitle('Connect an AI assistant')
        layout = QVBoxLayout(d)
        layout.addWidget(
            label(
                'On the machine where the assistant runs, open a terminal in the folder with the connector file and run:',
                'muted',
            )
        )
        command = QLineEdit('python serverlab_mcp.py pair')
        command.setReadOnly(True)
        layout.addWidget(command)
        layout.addWidget(label('Then paste this invitation. It works once and expires in five minutes.', 'muted'))
        text = QPlainTextEdit(raw)
        text.setReadOnly(True)
        text.setMaximumHeight(100)
        layout.addWidget(text)
        layout.addWidget(button('Copy invitation', lambda: QApplication.clipboard().setText(raw), 'primary'))
        layout.addWidget(
            label(
                'Safest: paste it in the terminal yourself. If you give it to the assistant instead, it explains '
                'what to run, and it stops working once used or after five minutes.',
                'muted',
            )
        )
        layout.addWidget(button('Close', d.accept))
        timer = QTimer(d)
        timer.setSingleShot(True)
        timer.timeout.connect(d.reject)
        timer.start(max(1, int((data['expires'] - time.time()) * 1000)))
        d.exec()

    def show_pair(self, data):
        import qrcode

        raw = json.dumps(data, separators=(',', ':'))
        d = QDialog(self)
        d.setWindowTitle('Pair Android device')
        layout = QVBoxLayout(d)
        layout.addWidget(label('Scan with ServerLab for Android • invitation expires in five minutes', 'eyebrow'))
        qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(raw)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        scale = max(3, 400 // len(matrix))
        pix = QPixmap(len(matrix) * scale, len(matrix) * scale)
        pix.fill(Qt.white)
        painter = QPainter(pix)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('black'))
        for y, row in enumerate(matrix):
            for x, value in enumerate(row):
                if value:
                    painter.drawRect(x * scale, y * scale, scale, scale)
        painter.end()
        image = label('')
        image.setPixmap(pix)
        image.setAlignment(Qt.AlignCenter)
        layout.addWidget(image)
        text = QPlainTextEdit(raw)
        text.setReadOnly(True)
        text.setMaximumHeight(100)
        layout.addWidget(text)
        layout.addWidget(button('Copy invitation JSON', lambda: QApplication.clipboard().setText(raw)))
        layout.addWidget(
            label(
                'Only share this invitation with the intended phone. Verify the address and certificate fingerprint on that phone.',
                'muted',
            )
        )
        layout.addWidget(button('Close', d.accept))
        timer = QTimer(d)
        timer.setSingleShot(True)
        timer.timeout.connect(d.reject)
        timer.start(max(1, int((data['expires'] - time.time()) * 1000)))
        d.exec()

    def revoke(self):
        index = self.table.currentRow()
        if index < 0:
            raise ValueError('Select a device first.')
        d = self.devices[index]
        if (
            QMessageBox.question(
                self,
                'Revoke device',
                'Remove access for ' + d['name'] + '?',
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            == QMessageBox.Yes
        ):
            self.call('mobile_revoke', {'device': d['id']}, self.render)
