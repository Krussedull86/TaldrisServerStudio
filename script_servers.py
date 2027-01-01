"""Test servers that have their own start scripts. ServerLab runs the scripts and follows the server.

The list is stored in the data folder on this PC. Passwords stay in the scripts' own configuration files:
the command line of a server is only compared with its marker, never shown or logged.
"""

import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

import psutil

PROGRAMS = ('DayZServer_x64.exe', 'DayZDiag_x64.exe')
ERRORS = re.compile(r"Can't compile|SCRIPT\s+\(E\)|Virtual Machine Exception|NULL pointer", re.I)
LOG_BYTES = 2_000_000


def read_list(home):
    """Return (servers, problem). One unusable entry does not hide the others."""
    file = Path(home) / 'test_servers.json'
    try:
        data = json.loads(file.read_text('utf-8-sig'))
    except FileNotFoundError:
        return [], ''
    except (OSError, ValueError) as error:
        return [], 'The list of test servers cannot be read: ' + str(error)
    servers, problems = [], []
    for entry in data if isinstance(data, list) else [None]:
        try:
            servers.append(check(entry))
        except ValueError as error:
            problems.append(str(error))
    return servers, '\n'.join(problems)


def check(entry):
    if not isinstance(entry, dict):
        raise ValueError('The list of test servers has an invalid entry.')
    name = entry.get('name')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('A test server has no name.')
    start = entry.get('start')
    if not isinstance(start, list) or not start or not all(isinstance(a, str) and a for a in start):
        raise ValueError(name + ': the start command must be a list of texts.')
    for field in ('folder', 'marker', 'logs'):
        if not isinstance(entry.get(field), str) or not entry[field].strip():
            raise ValueError(name + ': ' + field + ' is missing.')
    if len(entry['marker']) < 8:
        raise ValueError(name + ': the marker is too short to identify one server.')
    if not isinstance(entry.get('port'), int) or not 1024 <= entry['port'] <= 65533:
        raise ValueError(name + ': the port is invalid.')
    try:
        re.compile(entry.get('ready', ''))
    except (re.error, TypeError):
        raise ValueError(name + ': the ready text is invalid.') from None
    return entry


def squeeze(text):
    return text.replace('/', '\\').casefold()


def find(entry):
    """The server process, recognised by program and its own configuration, never by name alone."""
    marker = squeeze(entry['marker'])
    for process in psutil.process_iter(['name']):
        if process.info['name'] not in PROGRAMS:
            continue
        try:
            if any(marker in squeeze(a) for a in process.cmdline()):
                return process
        except psutil.Error:
            continue
    return None


def other_servers(entry):
    mine = find(entry)
    return [
        p.pid
        for p in psutil.process_iter(['name'])
        if p.info['name'] in PROGRAMS and (mine is None or p.pid != mine.pid)
    ]


def port_used(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind(('0.0.0.0', port))
        except OSError:
            return True
    return False


def check_start(entry):
    """Raise when the server must not be started now."""
    if find(entry):
        raise ValueError(entry['name'] + ' is already running.')
    others = other_servers(entry)
    if others:
        raise ValueError('Another DayZ server is running on this PC. Stop it first, so memory and ports are free.')
    if not Path(entry['folder']).is_dir():
        raise ValueError('The folder is not available: ' + entry['folder'])
    if port_used(entry['port']):
        raise ValueError(f'Port {entry["port"]} is in use by another program.')
    need = entry.get('free_memory_gb', 6)
    free = psutil.virtual_memory().available / 2**30
    if free < need:
        raise ValueError(f'{free:.1f} GB memory is free, and {entry["name"]} needs {need} GB.')


def start_log(home, entry):
    return Path(home) / 'test_server_logs' / (re.sub(r'[^A-Za-z0-9]+', '-', entry['name']).strip('-') + '.log')


def launch(command, folder, output):
    return subprocess.Popen(
        command,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=output,
        stderr=subprocess.STDOUT,
        env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'},
        # The server must keep running when this window is closed.
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
    )


def start(home, entry):
    check_start(entry)
    log = start_log(home, entry)
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'wb') as output:
        process = launch(entry['start'], entry['folder'], output)
    return process


def start_helper(entry):
    """A helper such as a memory guard, started together with the server unless it already runs."""
    helper = entry.get('helper')
    if not helper:
        return False
    marker = squeeze(helper[-1])
    for process in psutil.process_iter(['cmdline']):
        if process.pid != os.getpid() and any(squeeze(a) == marker for a in process.info['cmdline'] or []):
            return False
    launch(helper, entry['folder'], subprocess.DEVNULL)
    return True


def close_windows(pid):
    """Ask the program to close, like pressing X. Returns how many windows were asked."""
    import win32con
    import win32gui
    import win32process

    found = []

    def visit(window, _):
        if win32process.GetWindowThreadProcessId(window)[1] == pid and win32gui.IsWindowVisible(window):
            found.append(window)
        return True

    win32gui.EnumWindows(visit, None)
    for window in found:
        win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
    return len(found)


def stop(entry):
    """Ask the server to close. It is never killed from here."""
    process = find(entry)
    if process is None:
        raise ValueError(entry['name'] + ' is not running.')
    if entry.get('stop_file'):
        Path(entry['stop_file']).write_text('1', 'ascii')
    elif not close_windows(process.pid):
        raise ValueError('The server has no window to close. It is still running.')


def newest_log(entry, since):
    files = [f for f in Path(entry['logs']).glob(entry.get('log_pattern', 'script_*.log')) if f.is_file()]
    files = [f for f in files if f.stat().st_mtime >= since - 2]
    return max(files, key=lambda f: f.stat().st_mtime, default=None)


def read_end(path):
    with open(path, 'rb') as file:
        file.seek(0, 2)
        file.seek(max(0, file.tell() - LOG_BYTES))
        return file.read().decode('utf-8', 'replace')


def status(home, entry):
    """state is stopped, starting or ready. Errors come only from the log of the running server."""
    process = find(entry)
    result = dict(state='stopped', memory=0, minutes=0, errors=[], log='', tail='')
    if process is None:
        try:
            result['tail'] = '\n'.join(read_end(start_log(home, entry)).splitlines()[-8:])
        except OSError:
            pass
        return result
    try:
        since = process.create_time()
        result.update(
            state='starting',
            memory=process.memory_info().rss / 2**30,
            minutes=int((time.time() - since) // 60),
        )
        path = newest_log(entry, since)
        if path:
            lines = read_end(path).splitlines()
            result.update(
                log=str(path),
                tail='\n'.join(lines[-200:]),
                errors=[line.strip()[:300] for line in lines if ERRORS.search(line)][:20],
            )
            if entry.get('ready') and any(re.search(entry['ready'], line) for line in lines):
                result['state'] = 'ready'
    except (OSError, psutil.Error):
        pass
    return result
