"""Events from the server mod, and commands to it. Everything the mod writes is checked before it is stored."""

import json
import math
import re
import time
import uuid

from core import local_path

RING = 120
MAX_ROWS = 200000
WORD = re.compile(r'[a-z0-9_]{1,40}')
SOURCE = re.compile(r'[A-Za-z0-9_ .-]{1,40}')
COMMAND = re.compile(r'[A-Za-z0-9_.-]{1,40}')
NAMES = dict(
    player_death='Player deaths',
    infected_death='Infected killed',
    shot='Shots fired',
    player_connect='Players joining',
    player_disconnect='Players leaving',
    base_built='Base parts built',
    base_destroyed='Base parts destroyed',
    tent_placed='Tents placed',
)
SCHEMA = '''CREATE TABLE IF NOT EXISTS events(profile TEXT, ts REAL, source TEXT, type TEXT, x REAL, z REAL, text TEXT, amount REAL);
CREATE INDEX IF NOT EXISTS events_lookup ON events(profile,type,ts);
CREATE TABLE IF NOT EXISTS event_batches(profile TEXT, session TEXT, batch INTEGER, ts REAL, dropped INTEGER, PRIMARY KEY(profile,session,batch));'''


def members(value):
    return {(k[3:] if k.startswith('CDS') else k): v for k, v in value.items()} if isinstance(value, dict) else {}


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Invalid number from the server mod.')
    return float(value)


def plain(text, most=120):
    if not isinstance(text, str):
        raise ValueError('Invalid text from the server mod.')
    return ''.join(c if c.isprintable() else ' ' for c in text)[:most]


def extras(raw, size):
    """The API part of a snapshot. Empty for the older mod."""
    commands, metrics, vehicles = (raw.get(k) or [] for k in ('Commands', 'Metrics', 'VehicleList'))
    if any(not isinstance(v, list) or len(v) > most for v, most in ((commands, 50), (metrics, 100), (vehicles, 300))):
        raise ValueError('Server mod lists exceed limits.')
    result = dict(
        api=int(number(raw.get('ApiVersion', 0), 0, 1000)),
        commands_allowed=bool(raw.get('CommandsAllowed')),
        commands=[c for c in commands if isinstance(c, str) and COMMAND.fullmatch(c)],
        metrics=[],
        vehicles=[],
    )
    for item in map(members, metrics):
        try:
            value = number(item.get('Value', 0), -1e15, 1e15)
            result['metrics'].append(dict(source=plain(item['Source'], 40), name=plain(item['Name'], 40), value=value))
        except (KeyError, ValueError):
            continue  # one faulty mod must not hide the others
    for item in map(members, vehicles):
        try:
            x, z = (number(item[k], 0, size) for k in ('X', 'Z'))
            health = number(item.get('Health', 0), 0, 100)
            result['vehicles'].append(dict(type=plain(item['Type'], 80), x=x, z=z, health=health))
        except (KeyError, ValueError):
            continue
    return result


def batch(raw, bridge, size, written):
    raw = members(raw)
    if not bridge or raw.get('BridgeId') != bridge or raw.get('Schema') != 1:
        raise ValueError('Unknown event source.')
    session, uptime = plain(raw.get('Session'), 80), number(raw.get('Uptime'), 0, 1e10)
    rows = raw.get('Events')
    if not session or not isinstance(rows, list) or len(rows) > 200:
        raise ValueError('Invalid event batch.')
    events = []
    for item in map(members, rows):
        try:
            if not WORD.fullmatch(item['Type']) or not SOURCE.fullmatch(item['Source']):
                continue
            at = written - max(0, uptime - number(item['Uptime'], 0, 1e10))
            x, z = (number(item[k], 0, size) for k in ('X', 'Z'))
            amount = number(item.get('Amount', 1), -1e12, 1e12)
            actor = plain(item.get('Actor', ''), 64)
            actor_id = item.get('ActorId', '')
            actor_id = actor_id if isinstance(actor_id, str) and re.fullmatch(r'7656119\d{10}', actor_id) else ''
            events.append(
                (at, item['Source'], item['Type'], x, z, plain(item.get('Text', '')), amount, actor, actor_id)
            )
        except (KeyError, TypeError, ValueError):
            continue
    return session, int(number(raw.get('Batch'), 1, 2147483647)), int(number(raw.get('Dropped', 0), 0, 1e9)), events


def ingest(store, profile, folder, bridge, seen):
    """Reads new batches and returns the events that were new. seen maps file name to the time it was last read."""
    new = []
    for n in range(RING):
        path = folder / f'events{n}.json'
        try:
            info = path.stat()
            if seen.get(path.name) == info.st_mtime or info.st_size > 1024**2:
                continue
            raw = json.loads(path.read_text('utf-8-sig'))
            session, number_, dropped, events = batch(raw, bridge, float(profile['map_size']), info.st_mtime)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError):
            continue  # being written, or not ours; tried again next time
        with store.lock, store.db() as db:
            fresh = db.execute(
                'INSERT OR IGNORE INTO event_batches VALUES(?,?,?,?,?)',
                (profile['id'], session, number_, info.st_mtime, dropped),
            ).rowcount
            if fresh:
                import player_tracking

                plain_events = [e[:7] for e in events]
                db.executemany(
                    'INSERT INTO events VALUES(?,?,?,?,?,?,?,?)', [(profile['id'], *e) for e in plain_events]
                )
                player_tracking.record_actions(db, profile['id'], events)
                new.extend(plain_events)
        seen[path.name] = info.st_mtime
    return new


def prune(db, key, cutoff):
    db.execute('DELETE FROM events WHERE profile=? AND ts<?', (key, cutoff))
    # Batch numbers outlive the files in the ring, so an old file is never counted twice.
    db.execute('DELETE FROM event_batches WHERE profile=? AND ts<?', (key, cutoff - 30 * 86400))
    extra = db.execute('SELECT COUNT(*) FROM events WHERE profile=?', (key,)).fetchone()[0] - MAX_ROWS
    if extra > 0:
        db.execute(
            'DELETE FROM events WHERE rowid IN (SELECT rowid FROM events WHERE profile=? ORDER BY ts LIMIT ?)',
            (key, extra),
        )


def summary(store, key, since):
    with store.lock, store.db() as db:
        totals = db.execute(
            'SELECT source,type,SUM(CASE WHEN type=\'shot\' THEN amount ELSE 1 END),MAX(ts) FROM events'
            ' WHERE profile=? AND ts>=? GROUP BY source,type ORDER BY source,type LIMIT 200',
            (key, since),
        ).fetchall()
        dropped = db.execute(
            'SELECT COALESCE(SUM(dropped),0) FROM event_batches WHERE profile=? AND ts>=?', (key, since)
        ).fetchone()[0]
    return dict(
        totals=[
            dict(source=s, type=t, name=NAMES.get(t, t.replace('_', ' ').capitalize()), count=round(n), last=at)
            for s, t, n, at in totals
        ],
        dropped=dropped,
    )


def places(store, key, kind, since):
    """Where one kind of event happened, per 100 m square."""
    with store.lock, store.db() as db:
        rows = db.execute(
            'SELECT CAST(x/100 AS INTEGER),CAST(z/100 AS INTEGER),SUM(CASE WHEN type=\'shot\' THEN amount ELSE 1 END)'
            ' FROM events WHERE profile=? AND type=? AND ts>=? GROUP BY 1,2 ORDER BY 3 DESC LIMIT 5000',
            (key, kind, since),
        ).fetchall()
    return [dict(x=x * 100 + 50, z=z * 100 + 50, count=n) for x, z, n in rows]


def send(profile, sample, name, argument, wait=10):
    """Runs one command the server mods have registered, and returns the answer."""
    if not sample:
        raise ValueError('The server mod is not connected.')
    if not sample.get('commands_allowed'):
        raise ValueError('Commands are off. Turn them on under Collection settings, install the mod and restart.')
    if name not in sample['commands']:
        raise ValueError('The server mods have not registered this command.')
    if not isinstance(argument, str) or len(argument) > 200 or not argument.isprintable():
        raise ValueError('The argument must be one line of up to 200 characters.')
    folder = local_path(profile['root'], profile['profiles']) / 'CDSTelemetry'
    bridge = json.loads((folder / 'config.json').read_text('utf-8'))['BridgeId']
    key = uuid.uuid4().hex
    target, answer = folder / 'command.json', folder / 'result.json'
    if target.exists():
        raise ValueError('Another command is waiting for the server.')
    temporary = folder / f'command-{key}.tmp'
    data = dict(CDSBridgeId=bridge, CDSId=key, CDSCommandName=name, CDSArgument=argument)
    temporary.write_text(json.dumps(data), encoding='utf-8')
    temporary.replace(target)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.2)
        try:
            result = members(json.loads(answer.read_text('utf-8-sig')))
        except (OSError, ValueError):
            continue
        if result.get('Id') == key and result.get('BridgeId') == bridge:
            text = plain(result.get('Text', ''), 200)
            if not result.get('Done'):
                raise ValueError(text or 'The server refused the command.')
            return text or 'Done.'
    try:
        target.unlink()  # taken back, so it cannot run later
    except FileNotFoundError:
        raise ValueError('The server took the command but did not answer. Check the server log before trying again.')
    raise ValueError('The server did not take the command in time. It was withdrawn.')
