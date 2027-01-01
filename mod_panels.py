"""Local control panels that belong to mods: where they are, which server they control, and their process.

Program locations are stored in the data folder on this PC, never in the application itself.
"""

import json
import os
import subprocess
from collections import namedtuple
from pathlib import Path

import psutil

from loot_engine import atomic

Panel = namedtuple('Panel', 'title program port settings own_server dirty_script')

PANELS = {
    'weather': Panel(
        title='Taldris Weather',
        program='TaldrisPanel.exe',
        port=8791,
        # Without this file in the server profile the panel has nothing to edit.
        settings='TaldrisZoneWeather/Config_v112.json',
        own_server='Weather test server',
        # The bar with unsaved changes is the element named "lagre" in the panel page.
        dirty_script="!(document.getElementById('lagre') || {hidden: true}).hidden",
    ),
}
OWN = 'own'
SELECTED = 'selected'


def project_folder(program):
    """The panel controls its own test server only while it lies in its project folder."""
    folder = Path(program).resolve().parent
    return next((f for f in (folder, *list(folder.parents)[:2]) if (f / 'verktoy/Bygg.ps1').is_file()), None)


def remembered_profile(program):
    """The panel program can remember another server; then it would not open its test server."""
    project = project_folder(program)
    try:
        return str(json.loads((project / 'kjoring/panel.json').read_text('utf-8')).get('profile') or '')
    except (OSError, ValueError, TypeError, AttributeError):
        return ''


class PanelSettings:
    def __init__(self, home):
        self.file = Path(home) / 'mod_panels.json'

    def read(self, key):
        try:
            data = json.loads(self.file.read_text('utf-8'))
            entry = data.get(key)
        except (OSError, ValueError, AttributeError):
            entry = None
        return entry if isinstance(entry, dict) else {}

    def write(self, key, **changes):
        try:
            data = json.loads(self.file.read_text('utf-8'))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data[key] = {**self.read(key), **changes}
        atomic(self.file, json.dumps(data, ensure_ascii=False, indent=2))


def check_program(key, path):
    path = Path(path)
    if not path.is_absolute() or not path.is_file() or path.name.casefold() != PANELS[key].program.casefold():
        raise ValueError('Choose the file ' + PANELS[key].program + '.')
    return str(path)


def target(key, program, source, profile):
    """Return (name, arguments) for the server the panel is going to control."""
    panel = PANELS[key]
    if source == OWN:
        if project_folder(program) is None:
            raise ValueError('The test server is only available when the panel lies in its project folder.')
        other = remembered_profile(program)
        if other:
            raise ValueError(
                'The panel is set to another server folder: '
                + other
                + '\nOpen the panel program and press “Use the test server” first.'
            )
        return panel.own_server, []
    if not profile.get('root'):
        raise ValueError('Choose a server folder for this server first.')
    from core import local_path

    folder = local_path(profile['root'], profile['profiles'])
    if not (folder / panel.settings).is_file():
        raise ValueError(
            profile['name'] + ' has no ' + panel.title + ' settings yet.\nMissing file: ' + str(folder / panel.settings)
        )
    return profile['name'], ['--profil', str(folder)]


class PanelProcess:
    """One panel program started by this window. Test servers started from the panel are left alone."""

    def __init__(self, key, settings):
        self.key = key
        self.settings = settings
        self.proc = None

    def start(self, program, arguments):
        self.stop()
        self.stop_previous()
        self.proc = subprocess.Popen(
            [program, '--stille', '--port', str(PANELS[self.key].port), *arguments],
            cwd=str(Path(program).parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        try:
            self.settings.write(self.key, pid=self.proc.pid, started=psutil.Process(self.proc.pid).create_time())
        except psutil.Error:
            pass

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    @staticmethod
    def family(process):
        """The program and its unpacked copy, but not PowerShell or DayZ started from the panel."""
        path = os.path.normcase(process.exe())
        result = [process]
        for child in process.children(recursive=True):
            try:
                if os.path.normcase(child.exe()) == path:
                    result.append(child)
            except psutil.Error:
                continue
        return result

    def port(self):
        """The port this very program listens on, so another program on the port is never shown."""
        if not self.running():
            return None
        try:
            for process in self.family(psutil.Process(self.proc.pid)):
                for c in process.net_connections('tcp'):
                    if c.status == psutil.CONN_LISTEN and c.laddr.ip == '127.0.0.1':
                        return c.laddr.port
        except psutil.Error:
            pass
        return None

    def end(self, process):
        try:
            family = self.family(process)
        except psutil.Error:
            return
        for p in family:
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=3)

    def stop(self):
        if self.proc is None:
            return
        try:
            self.end(psutil.Process(self.proc.pid))
        except psutil.Error:
            pass
        self.proc = None
        self.settings.write(self.key, pid=None, started=None)

    def stop_previous(self):
        """Close a panel left behind when this window was ended abruptly. Identity is checked first."""
        entry = self.settings.read(self.key)
        try:
            process = psutil.Process(int(entry['pid']))
            if (
                abs(process.create_time() - float(entry['started'])) < 1
                and Path(process.exe()).name.casefold() == PANELS[self.key].program.casefold()
            ):
                self.end(process)
        except (KeyError, TypeError, ValueError, psutil.Error):
            pass
