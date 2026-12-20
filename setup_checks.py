"""What a server profile still needs before players can use it. Reads files only."""

import re
from collections import namedtuple
from pathlib import Path

from core import local_path, mod_path
from windows_firewall import mask_config

Check = namedtuple('Check', 'key title state detail page')


def setup_checks(profile):
    """States: ok, todo (needed to run as configured) and optional."""
    root = profile.get('root', '').strip()
    if not root:
        return [Check('folder', 'Server folder', 'todo', 'Choose where the DayZ server is installed.', 'setup')]
    checks = []
    exe = Path(root) / 'DayZServer_x64.exe'
    if exe.is_file():
        checks.append(Check('server', 'DayZ server files', 'ok', root, 'settings'))
    else:
        checks.append(Check('server', 'DayZ server files', 'todo', 'DayZServer_x64.exe is not in ' + root, 'setup'))

    text = None
    try:
        text = local_path(root, profile['config']).read_text('utf-8-sig')
        checks.append(Check('config', 'Server configuration', 'ok', profile['config'], 'config'))
    except (OSError, ValueError):
        detail = profile['config'] + ' is missing or unreadable.'
        checks.append(Check('config', 'Server configuration', 'todo', detail, 'setup'))

    if not profile.get('query_enabled', True):
        checks.append(Check('query', 'Steam query port', 'optional', 'Skipped for local testing.', 'settings'))
    elif text is not None:
        ports = re.findall(r'\bsteamQueryPort\s*=\s*(\d+)\s*;', mask_config(text), re.I)
        if len(ports) == 1:
            checks.append(Check('query', 'Steam query port', 'ok', 'UDP ' + ports[0], 'config'))
        else:
            detail = 'Set steamQueryPort once so launchers can find the server.'
            checks.append(Check('query', 'Steam query port', 'todo', detail, 'config'))

    enabled = [m for m in profile['mods'] if m.get('enabled', True)]
    missing = [m.get('title') or m['folder'] for m in enabled if not mod_path(profile, m).is_dir()]
    if missing:
        names = ', '.join(missing[:3]) + (f' and {len(missing) - 3} more' if len(missing) > 3 else '')
        checks.append(Check('mods', 'Mods', 'todo', 'Not installed: ' + names, 'mods'))
    elif enabled:
        checks.append(Check('mods', 'Mods', 'ok', f'{len(enabled)} enabled and installed', 'mods'))
    else:
        checks.append(Check('mods', 'Mods', 'optional', 'No mods enabled.', 'workshop'))

    from rcon_client import credentials

    try:
        credentials(profile)
        checks.append(Check('rcon', 'RCon', 'ok', 'Countdowns and player actions available.', 'rcon'))
    except (OSError, ValueError):
        detail = 'Needed for player messages, kicks and manual countdowns.'
        checks.append(Check('rcon', 'RCon', 'optional', detail, 'rcon'))
    return checks
