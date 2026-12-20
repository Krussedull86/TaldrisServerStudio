"""What a paired AI assistant may read about one server. Never writes, and masks what identifies players."""

import re
from pathlib import Path

from core import local_path

KINDS = {'rpt': '.rpt', 'admin': '.adm', 'script': '.log'}
TAIL = 512 * 1024
MAX_LINES = 300
MAX_TEXT = 40000

# IP addresses and ports, Steam IDs, BattlEye GUIDs and the hashed IDs DayZ writes to its admin log.
IDENTIFIERS = (
    (re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?\b'), '[address]'),
    (re.compile(r'\b7656119\d{10}\b'), '[steam id]'),
    (re.compile(r'\b[0-9a-fA-F]{32}\b'), '[guid]'),
    (re.compile(r'\b(id\s*=\s*)[A-Za-z0-9+/_-]{20,}={0,2}'), r'\1[player id]'),
)


def mask(text):
    for pattern, replacement in IDENTIFIERS:
        text = pattern.sub(replacement, text)
    return text


def folder(profile):
    if not profile.get('root', '').strip():
        raise ValueError('This server has no folder yet.')
    return local_path(profile['root'], profile['profiles'])


def files(profile, suffixes):
    """Matching files in the profile folder, newest first. Links are skipped so nothing outside is read."""
    found = []
    place = folder(profile)
    if not place.is_dir():
        return found
    for item in place.iterdir():
        if item.suffix.casefold() not in suffixes or item.is_symlink():
            continue
        try:
            info = item.stat()
        except OSError:  # rotated away while listing
            continue
        if item.is_file():
            found.append((info.st_mtime, info.st_size, item))
    return sorted(found, key=lambda entry: entry[0], reverse=True)


def is_crash(path):
    return path.suffix.casefold() == '.mdmp' or path.name.casefold().startswith('crash')


def describe(entries, limit):
    return [dict(name=mask(p.name), size_kb=round(size / 1024), modified=at) for at, size, p in entries[:limit]]


def report(profile, runtime):
    mods = [
        dict(
            name=m.get('title') or m.get('folder', ''),
            enabled=m.get('enabled', True),
            # Only Workshop mods with both dates known can be compared.
            update_waiting=bool(
                m.get('installed_updated') and (m.get('remote_updated') or 0) > m.get('installed_updated')
            ),
        )
        for m in profile.get('mods', [])
    ]
    result = dict(
        mods=mods,
        disk_free_gb=runtime.get('disk_free_gb'),
        automatic_crash_recovery=bool(profile.get('crash_recovery')),
        scheduled_restart=bool(profile.get('scheduled_restart')),
        maintenance=profile.get('maintenance_state', ''),
        maintenance_error=str(profile.get('maintenance_error') or '')[:500],
        crashes=[],
        logs=[],
        note='',
    )
    try:
        entries = files(profile, {'.mdmp', *KINDS.values()})
    except (OSError, ValueError) as error:
        result['note'] = 'Logs are unavailable: ' + (str(error) if isinstance(error, ValueError) else 'unreadable.')
        return result
    result['crashes'] = describe([e for e in entries if is_crash(e[2])], 10)
    result['logs'] = describe([e for e in entries if not is_crash(e[2])], 15)
    return result


def read_log(profile, kind, lines=100, search=''):
    """The end of the newest log of one kind, optionally only the lines that contain some text."""
    if kind not in (*KINDS, 'crash'):
        raise ValueError('Choose a log: rpt, admin, script or crash.')
    if type(lines) is not int or not 1 <= lines <= MAX_LINES:
        raise ValueError(f'Choose 1–{MAX_LINES} lines.')
    if not isinstance(search, str) or len(search) > 100:
        raise ValueError('Search text can be up to 100 characters.')
    suffix = '.log' if kind == 'crash' else KINDS[kind]
    entries = [e for e in files(profile, {suffix}) if is_crash(e[2]) == (kind == 'crash')]
    if not entries:
        raise ValueError('No log of this kind was found.')
    at, size, path = entries[0]
    with Path(path).open('rb') as file:
        file.seek(max(0, size - TAIL))
        rows = file.read(TAIL).decode('utf-8', errors='replace').splitlines()
    if size > TAIL:
        rows = rows[1:]  # the first line is cut in the middle
    rows = [mask(row) for row in rows]
    if search:  # after masking, so a search cannot confirm a hidden address or ID
        rows = [row for row in rows if search.casefold() in row.casefold()]
    text = '\n'.join(rows[-lines:])
    return dict(
        file=mask(path.name),
        modified=at,
        matching_lines=len(rows),
        searched_only_the_end=size > TAIL,
        text=text[-MAX_TEXT:],
    )
