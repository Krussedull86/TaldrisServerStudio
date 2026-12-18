"""Per-user Windows installation with a stable launcher and side-by-side versions."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from release_info import VERSION, BUILD
from windows_firewall import ps_quote

NAME = 'ServerLab'
REGKEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\TaldrisServerStudio'


def read_install(home):
    path = Path(home) / 'installation.json'
    return json.loads(path.read_text('utf-8')) if path.is_file() else None


def launcher_target(home):
    info = read_install(home)
    if not info or Path(sys.executable).resolve() != Path(info['launcher']).resolve():
        return None
    active = Path(home) / 'active_program.json'
    target = Path(json.loads(active.read_text('utf-8'))['exe']) if active.is_file() else Path(info['initial_exe'])
    target = target.resolve()
    if (
        not target.is_relative_to((Path(home) / 'program_versions').resolve())
        or target.name != 'TaldrisServerStudio.exe'
        or not target.is_file()
    ):
        raise ValueError('The installed application file is missing. Reinstall from the downloaded EXE.')
    return target


def register_windows(root, home, launcher):
    import winreg
    import win32com.client
    import pythoncom

    pythoncom.CoInitialize()
    shell = win32com.client.Dispatch('WScript.Shell')
    links = [
        Path(shell.SpecialFolders('Programs')) / NAME / (NAME + '.lnk'),
        Path(shell.SpecialFolders('Desktop')) / (NAME + '.lnk'),
    ]
    legacy = [
        path
        for previous_name in ('Taldris Server Studio', 'CruzDoodelZ Server Studio', 'DZSA Tools')
        for path in (
            Path(shell.SpecialFolders('Programs')) / previous_name / (previous_name + '.lnk'),
            Path(shell.SpecialFolders('Desktop')) / (previous_name + '.lnk'),
        )
    ]
    for old in legacy:
        if old.is_file():
            previous = shell.CreateShortcut(str(old))
            if Path(previous.TargetPath).resolve() == Path(launcher).resolve():
                old.unlink()
    for path in links:
        path.parent.mkdir(parents=True, exist_ok=True)
        shortcut = shell.CreateShortcut(str(path))
        shortcut.TargetPath = str(launcher)
        shortcut.Arguments = '--home "' + str(home) + '"'
        shortcut.WorkingDirectory = str(root)
        shortcut.IconLocation = str(launcher) + ',0'
        shortcut.Save()
    powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = root / 'Avinstaller.ps1'
    # Only installation files and our own shortcuts are removed. Agent, versions,
    # settings and DayZ data stay outside this folder and are never stopped.
    script.write_text(
        "$ErrorActionPreference='Stop'\n"
        + '\n'.join('Remove-Item -LiteralPath ' + ps_quote(p) + ' -Force -ErrorAction SilentlyContinue' for p in links)
        + "\nRemove-Item -LiteralPath 'HKCU:\\"
        + REGKEY
        + "' -Recurse -Force -ErrorAction SilentlyContinue\nRemove-Item -LiteralPath "
        + ps_quote(Path(home) / 'installation.json')
        + " -Force -ErrorAction SilentlyContinue\nSet-Location $env:TEMP\nRemove-Item -LiteralPath "
        + ps_quote(root)
        + " -Recurse -Force\n",
        encoding='utf-8-sig',
    )
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGKEY) as key:
        values = {
            'DisplayName': NAME,
            'DisplayVersion': f'{VERSION} (build {BUILD})',
            'Publisher': 'CruzDoodelZ',
            'InstallLocation': str(root),
            'DisplayIcon': str(launcher),
            'UninstallString': f'"{powershell}" -NoProfile -ExecutionPolicy Bypass -File "{script}"',
        }
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name in ('NoModify', 'NoRepair'):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1)
    del shell
    pythoncom.CoUninitialize()
    try:
        from shell_identity import refresh_shortcuts

        icon = refresh_shortcuts(root, home, launcher)
        if icon:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGKEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, 'DisplayIcon', 0, winreg.REG_SZ, icon)
    except Exception as error:
        import warnings

        warnings.warn('Could not refresh CDS taskbar shortcuts: ' + str(error), RuntimeWarning)


def install(home):
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        raise ValueError('Install from the downloaded Windows EXE.')
    home = Path(home).resolve()
    source = Path(sys.executable).resolve()
    root = (Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'TaldrisServerStudio').resolve()
    if home == root or home.is_relative_to(root) or root.is_relative_to(home):
        raise ValueError('The data folder must be outside the application installation folder.')
    tag = f'v{VERSION}.b{BUILD}'
    target = home / 'program_versions' / tag / 'TaldrisServerStudio.exe'
    target.parent.mkdir(parents=True, exist_ok=True)

    def copy_once(src, dest):
        if dest.exists():
            if hashlib.sha256(dest.read_bytes()).digest() != hashlib.sha256(src.read_bytes()).digest():
                raise ValueError('The version folder contains a different executable. Install a newer release.')
            return
        temp = dest.with_suffix('.installing')
        shutil.copy2(src, temp)
        temp.replace(dest)

    copy_once(source, target)
    root.mkdir(parents=True, exist_ok=True)
    launcher = root / 'TaldrisServerStudio.exe'
    # The launcher only forwards to the active version; never replace a running file.
    if not launcher.exists():
        copy_once(source, launcher)
    register_windows(root, home, launcher)
    info = dict(launcher=str(launcher), initial_exe=str(target), version=VERSION, build=BUILD)
    from host_security import atomic_private

    atomic_private(home / 'installation.json', info)
    (home / 'portable_mode.json').unlink(missing_ok=True)
    # Preserve a newer agent-selected version if an older installer is opened.
    active = home / 'active_program.json'
    previous = json.loads(active.read_text('utf-8')).get('exe', '') if active.is_file() else ''
    import re

    match = re.search(r'(?:dev-)?v(\d+\.\d+\.\d+)\.b(\d+)', Path(previous).parent.name)
    if not match or tuple(map(int, match[1].split('.'))) + (int(match[2]),) <= tuple(map(int, VERSION.split('.'))) + (
        BUILD,
    ):
        atomic_private(active, {'exe': str(target)})
    return json.loads(active.read_text('utf-8'))['exe']


def refresh_version(home):
    info = read_install(home)
    if sys.platform != 'win32' or not info:
        return
    try:
        import winreg

        migrate = False
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, REGKEY, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
            ) as key:
                migrate = winreg.QueryValueEx(key, 'DisplayName')[0] != NAME
                winreg.SetValueEx(key, 'DisplayVersion', 0, winreg.REG_SZ, f'{VERSION} (build {BUILD})')
        except OSError:
            migrate = True
        launcher = Path(info['launcher'])
        if migrate:
            register_windows(launcher.parent, home, launcher)
        else:
            from shell_identity import refresh_shortcuts

            icon = refresh_shortcuts(launcher.parent, home, launcher)
            if icon:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGKEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, 'DisplayIcon', 0, winreg.REG_SZ, icon)
    except Exception as error:
        import warnings

        warnings.warn('Could not refresh ServerLab registration: ' + str(error), RuntimeWarning)
