"""What a paired AI assistant may read about one server. Never writes, and masks what identifies players."""

import re
from pathlib import Path

from core import local_path

KINDS = {'rpt': '.rpt', 'admin': '.adm', 'script': '.log', 'error': '.log'}
TAIL = 512 * 1024
SCAN = 8 * 1024 * 1024
MAX_PROBLEMS = 40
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


def is_kind(path, kind):
    if kind in ('script', 'error', 'crash'):
        name = path.name.casefold()
        actual = 'crash' if is_crash(path) else 'error' if name.startswith('error') else 'script'
        return actual == kind
    return True


def end_of(path, size, most):
    """The last lines of a file, masked."""
    with Path(path).open('rb') as file:
        file.seek(max(0, size - most))
        rows = file.read(most).decode('utf-8', errors='replace').splitlines()
    if size > most:
        rows = rows[1:]  # the first line is cut in the middle
    return [mask(row) for row in rows]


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
        raise ValueError('Choose a log: rpt, admin, script, error or crash.')
    if type(lines) is not int or not 1 <= lines <= MAX_LINES:
        raise ValueError(f'Choose 1–{MAX_LINES} lines.')
    if not isinstance(search, str) or len(search) > 100:
        raise ValueError('Search text can be up to 100 characters.')
    suffix = '.log' if kind == 'crash' else KINDS[kind]
    entries = [e for e in files(profile, {suffix}) if is_kind(e[2], kind)]
    if not entries:
        raise ValueError('No log of this kind was found.')
    at, size, path = entries[0]
    rows = end_of(path, size, TAIL)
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


STARTED = re.compile(r'\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d')
LINE = re.compile(r'\s*(\d{1,2}:\d\d:\d\d)(?:\.\d+)?\s+(.*)')
MARKED = re.compile(r'([A-Z][A-Z0-9_ ]*?)\s*\(([EWF])\):\s*(.*)')
VARYING = re.compile(r'0x[0-9a-fA-F]+|\d+\.\d+|\d{4,}')


def problems(rows):
    """Warnings and errors in one log. Repeats are counted, and a script error keeps its stack trace."""
    found, current = {}, None

    def close():
        if current:
            text = '\n'.join(current['text'])[:800]
            key = (current['level'], VARYING.sub('#', text))
            entry = found.setdefault(
                key, dict(level=key[0], area=current['area'], text=text, count=0, first=current['at'])
            )
            entry['count'] += 1
            entry['last'] = current['at']

    for row in rows:
        line = LINE.match(row)
        if not line:
            if current and row.strip() and len(current['text']) < 8:
                current['text'].append(row.strip())
            continue
        close()
        current = None
        at, body = line.groups()
        marked = MARKED.match(body)
        if marked:
            area, level, text = marked.groups()
            current = dict(at=at, area=area, level='warning' if level == 'W' else 'error', text=[text])
        elif body.startswith('Warning Message:'):
            current = dict(at=at, area='CONFIG', level='warning', text=[body.partition(':')[2].strip()])
        elif 'Virtual Machine Exception' in body:
            current = dict(at=at, area='SCRIPT', level='error', text=['Script exception'])
    close()
    return found


def sessions(entries):
    """Logs grouped by the server start in their names, newest first."""
    groups = {}
    for entry in entries:
        started = STARTED.search(entry[2].name)
        groups.setdefault(started.group() if started else '', []).append(entry)
    return sorted(groups.items(), key=lambda group: max(e[0] for e in group[1]), reverse=True)


def scan(entries):
    """The same problem is often in several logs, so the highest count is used rather than the sum."""
    merged = {}
    for _at, size, path in entries:
        for key, entry in problems(end_of(path, size, SCAN)).items():
            if key not in merged or entry['count'] > merged[key]['count']:
                merged[key] = entry
    return merged


def find_errors(profile):
    """Distinct problems since the latest start, which of them are new, and the latest crash log."""
    entries = files(profile, {'.rpt', '.log', '.mdmp'})
    starts = sessions([e for e in entries if not is_crash(e[2])])
    if not starts:
        raise ValueError('No log was found.')
    now = scan(starts[0][1])
    before = scan(starts[1][1]) if len(starts) > 1 else None
    listed = [dict(entry, new=None if before is None else key not in before) for key, entry in now.items()]
    listed.sort(key=lambda p: (p['level'] != 'error', p['new'] is False, p['area'] == 'CONFIG', -p['count']))
    crash = None
    crashes = [e for e in entries if is_crash(e[2])]
    readable = [e for e in crashes if e[2].suffix.casefold() == '.log']
    if readable:
        at, size, path = readable[0]
        rows = [row.strip() for row in end_of(path, size, TAIL) if row.strip()]
        marks = [i for i, row in enumerate(rows) if set(row) == {'-'}]
        block = rows[marks[-1] + 1 :] if marks else rows
        crash = dict(file=mask(path.name), modified=at, text='\n'.join(block[:20])[:3000])
    return dict(
        logs=[mask(e[2].name) for e in starts[0][1]],
        compared_with=starts[1][0] if len(starts) > 1 else None,
        errors=sum(p['level'] == 'error' for p in listed),
        warnings=sum(p['level'] == 'warning' for p in listed),
        problems=listed[:MAX_PROBLEMS],
        only_the_end_was_searched=any(size > SCAN for _at, size, _path in starts[0][1]),
        latest_crash_at=crashes[0][0] if crashes else None,  # a crash can leave a dump and no log
        latest_crash_log=crash,
    )
