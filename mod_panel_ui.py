"""A mod's own control panel shown as a page in the main window."""

import time
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from desktop import button, label
from mod_panels import OWN, PANELS, SELECTED, PanelProcess, PanelSettings, check_program, project_folder, target

START_SECONDS = 40


def allowed(url, port):
    """Only the panel's own address, and pictures the page makes itself."""
    if url.scheme() in ('blob', 'data'):
        return True
    return url.scheme() == 'http' and url.host() == 'localhost' and url.port() == port


class ModPanelPage(QWidget):
    def __init__(self, studio, key):
        super().__init__()
        self.studio = studio
        self.key = key
        self.panel = PANELS[key]
        self.settings = PanelSettings(studio.manager.home)
        self.process = PanelProcess(key, self.settings)
        self.view = None
        self.web_profile = None
        self.port = None
        self.shown = None  # (source, server id) the panel was started for
        self.shown_name = ''
        self.closed_by_user = False
        self.dirty = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(label('Control'))
        self.source = QComboBox()
        self.source.setMinimumWidth(260)
        self.source.activated.connect(lambda: self.studio.guard(self.choose_source))
        row.addWidget(self.source)
        self.open_button = button('Open panel', lambda: self.studio.guard(self.open_again), 'primary')
        self.close_button = button('Close panel', lambda: self.studio.guard(self.close_panel))
        self.browser_button = button('Open in browser', self.open_browser)
        self.program_button = button('Choose program…', lambda: self.studio.guard(self.choose_program))
        for b in (self.open_button, self.close_button, self.browser_button, self.program_button):
            row.addWidget(b)
        row.addStretch()
        layout.addLayout(row)
        self.status = label('', 'muted')
        layout.addWidget(self.status)
        self.filler = QWidget()
        layout.addWidget(self.filler, 1)
        self.wait = QTimer(self)
        self.wait.setInterval(300)
        self.wait.timeout.connect(self.check_started)
        self.watch = QTimer(self)
        self.watch.setInterval(1000)
        self.watch.timeout.connect(self.check_running)
        QApplication.instance().aboutToQuit.connect(self.dispose)
        self.load()

    # --- what to control ---
    def program(self):
        return self.settings.read(self.key).get('program', '')

    def wanted(self):
        source = self.source.currentData()
        return source, self.studio.p['id'] if source == SELECTED else ''

    def load(self):
        """Called when the selected server changes."""
        keep = self.source.currentData() or self.settings.read(self.key).get('source', OWN)
        program = self.program()
        self.source.blockSignals(True)
        self.source.clear()
        if program and project_folder(program):
            self.source.addItem(self.panel.own_server, OWN)
        self.source.addItem('Selected server: ' + self.studio.p['name'], SELECTED)
        self.source.setCurrentIndex(max(0, self.source.findData(keep)))
        self.source.blockSignals(False)
        if self.shown and self.shown != self.wanted():
            self.studio.guard(self.follow_selection)
        self.render()

    def choose_source(self):
        self.settings.write(self.key, source=self.source.currentData())
        self.follow_selection()

    def follow_selection(self):
        if self.shown == self.wanted():
            return
        if not self.may_leave():
            if self.shown[0] != self.source.currentData():
                self.source.setCurrentIndex(self.source.findData(self.shown[0]))
            self.render()
            return
        self.stop()
        self.closed_by_user = False
        if self.isVisible():
            self.start()

    def may_leave(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self,
            'Unsaved changes',
            'The panel has changes for ' + self.shown_name + ' that are not applied. Discard them?',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def choose_program(self):
        path, _ = QFileDialog.getOpenFileName(
            self, 'Choose the panel program', self.program(), self.panel.program + ' (' + self.panel.program + ')'
        )
        if path:
            self.use_program(path)

    def use_program(self, path):
        path = check_program(self.key, str(Path(path)))
        if not self.may_leave():
            return
        self.stop()
        self.settings.write(self.key, program=path)
        self.load()
        if self.isVisible():
            self.start()

    # --- start and stop ---
    def showEvent(self, event):
        super().showEvent(event)
        if not self.shown and not self.closed_by_user and self.program():
            QTimer.singleShot(0, lambda: self.isVisible() and not self.shown and self.try_start())

    def try_start(self):
        """Opening the page must not raise a dialog; the reason is shown on the page."""
        try:
            self.start()
        except (OSError, ValueError) as error:
            self.render(str(error))

    def open_again(self):
        self.closed_by_user = False
        if not self.program():
            self.choose_program()
        elif self.may_leave():
            self.stop()
            self.start()

    def start(self):
        program = self.program()
        if not program:
            return self.render()
        try:
            check_program(self.key, program)
            name, arguments = target(self.key, program, self.source.currentData(), self.studio.p)
            self.process.start(program, arguments)
        except (OSError, ValueError) as error:
            return self.render(str(error))
        self.shown = self.wanted()
        self.shown_name = name
        self.deadline = time.monotonic() + START_SECONDS
        self.wait.start()
        self.render()

    def check_started(self):
        self.port = self.process.port()
        if self.port:
            self.wait.stop()
            self.show_page()
            self.watch.start()
            self.render()
        elif not self.process.running() or time.monotonic() > self.deadline:
            self.stop()
            self.render('The panel did not start. Try “Open panel” again, or start the program by itself.')

    def check_running(self):
        if not self.process.running():
            self.stop()
            return self.render('The panel was closed from outside ServerLab.')
        if self.view is not None:
            self.view.page().runJavaScript(self.panel.dirty_script, self.set_dirty)

    def set_dirty(self, value):
        self.dirty = value is True and self.view is not None

    def close_panel(self):
        if self.may_leave():
            self.stop()
            self.closed_by_user = True
            self.render()

    def stop(self):
        self.wait.stop()
        self.watch.stop()
        self.drop_page()
        self.process.stop()
        self.shown = None
        self.shown_name = ''
        self.port = None
        self.dirty = False

    def open_browser(self):
        if self.port:
            QDesktopServices.openUrl(QUrl(f'http://localhost:{self.port}'))

    def render(self, problem=''):
        ready = self.port is not None
        self.close_button.setVisible(self.shown is not None)
        self.browser_button.setVisible(ready)
        self.open_button.setText('Reload panel' if ready else 'Open panel')
        self.open_button.setEnabled(not self.wait.isActive())
        if problem:
            text = problem
        elif self.wait.isActive():
            text = 'Starting the panel for ' + self.shown_name + ' …'
        elif ready:
            text = 'Changes here apply to: ' + self.shown_name
        elif not self.program():
            text = (
                'Press “Choose program…” and pick '
                + self.panel.program
                + '. The panel must be on the same PC as the server it controls.'
            )
        else:
            text = 'The panel is closed. A test server started from it keeps running.'
        self.status.setText(text)

    # --- the web page ---
    def show_page(self):
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
        from PySide6.QtWebEngineWidgets import QWebEngineView

        port = self.port

        class OnlyPanel(QWebEngineUrlRequestInterceptor):
            def interceptRequest(self, request):
                request.block(not allowed(request.requestUrl(), port))

        class Page(QWebEnginePage):
            def acceptNavigationRequest(self, url, kind, main):
                return allowed(url, port)

        home = Path(self.studio.manager.home) / 'panel_browser'
        self.web_profile = QWebEngineProfile('ServerLabPanel-' + self.key, self)
        self.web_profile.setPersistentStoragePath(str(home / self.key))
        self.web_profile.setCachePath(str(home / self.key / 'cache'))
        self.interceptor = OnlyPanel(self.web_profile)
        self.web_profile.setUrlRequestInterceptor(self.interceptor)
        self.web_profile.downloadRequested.connect(self.download)
        self.view = QWebEngineView(self)
        self.web_page = Page(self.web_profile, self)
        self.view.setPage(self.web_page)
        self.filler.hide()
        self.layout().addWidget(self.view, 1)
        self.view.setUrl(QUrl(f'http://localhost:{port}/'))

    def download(self, item):
        path, _ = QFileDialog.getSaveFileName(self, 'Save file', item.downloadFileName())
        if not path:
            return item.cancel()
        item.setDownloadDirectory(str(Path(path).parent))
        item.setDownloadFileName(Path(path).name)
        item.accept()

    def drop_page(self):
        if self.view is None:
            return
        import shiboken6

        view, page, profile = self.view, self.web_page, self.web_profile
        self.view = self.web_page = self.web_profile = None
        view.stop()
        self.layout().removeWidget(view)
        shiboken6.delete(page)
        shiboken6.delete(view)
        shiboken6.delete(profile)
        self.filler.show()

    def dispose(self):
        self.stop()
