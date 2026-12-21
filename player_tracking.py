"""Where players are, where they went, and what they did: for the server owner and an assistant they allowed.

Built from the ServerLab server mod. A player is known by name only when the owner turned on names, and by Steam
ID only when the owner turned on player IDs; without either there is nothing to follow. Kept as long as the
telemetry retention (1–30 days) and only on this PC.
"""

import re

import player_book

SCHEMA = """
CREATE TABLE IF NOT EXISTS trail(profile TEXT, ts REAL, name TEXT, steam TEXT, x REAL, z REAL, health REAL);
CREATE INDEX IF NOT EXISTS trail_lookup ON trail(profile, ts);
CREATE TABLE IF NOT EXISTS actions(profile TEXT, ts REAL, type TEXT, actor TEXT, steam TEXT, x REAL, z REAL,
    text TEXT, amount REAL);
CREATE INDEX IF NOT EXISTS actions_lookup ON actions(profile, ts);
"""
TRAIL_EVERY = 15  # seconds between stored positions per player
ACTION_NAMES = dict(
    item_picked='picked up',
    item_dropped='dropped',
    tent_placed='placed tent',
    base_built='built',
    base_destroyed='destroyed base part',
    player_kill='killed',
    player_death='died',
)


def known(player):
    return bool(player.get('id')) or not re.fullmatch(r'Player \S+', player.get('name', ''))


def record(db, key, now, players):
    """Positions from one snapshot, at most every TRAIL_EVERY seconds, for players who can be told apart."""
    last = db.execute('SELECT MAX(ts) FROM trail WHERE profile=?', (key,)).fetchone()[0] or 0
    if now - last < TRAIL_EVERY:
        return
    rows = [
        (
            key,
            now,
            p['name'] if not p['name'].startswith('Player ') else '',
            p.get('id', ''),
            p['x'],
            p['z'],
            p['health'],
        )
        for p in players
        if known(p)
    ]
    db.executemany('INSERT INTO trail VALUES(?,?,?,?,?,?,?)', rows)


def record_actions(db, key, events):
    rows = [(key, e[0], e[2], e[7], e[8], e[3], e[4], e[5], e[6]) for e in events if len(e) > 8 and (e[7] or e[8])]
    db.executemany('INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?)', rows)


def prune(db, key, cutoff):
    db.execute('DELETE FROM trail WHERE profile=? AND ts<?', (key, cutoff))
    db.execute('DELETE FROM actions WHERE profile=? AND ts<?', (key, cutoff))


def online(rows, sample):
    """RCon's player rows with where each one is and their health, when the server mod knows the name."""
    live = {x['name']: x for x in now_online(sample)} if sample else {}
    result = []
    for row in rows:
        seen = live.get(row['name'])
        result.append(dict(row, where=seen['where'] if seen else '', health=seen['health'] if seen else None))
    return result


def place(x, z):
    """Kilometres from the south-west corner of the map, as on map sites such as iZurvive."""
    return f'{x / 1000:.1f} km east, {z / 1000:.1f} km north'


def who(players, wanted):
    """Players matching a name (part of it), Steam ID or BattlEye GUID."""
    wanted = str(wanted).strip()
    if not wanted:
        raise ValueError('Say which player: a name, Steam ID or BattlEye GUID.')
    low = wanted.casefold()
    out = []
    for p in players:
        ids = {p.get('id', '')} | ({player_book.guid(p['id'])} if p.get('id') else set())
        if low in ids or wanted in ids or (p.get('name') and low in p['name'].casefold()):
            out.append(p)
    return out


def now_online(sample):
    """Everyone on the server in the latest snapshot, with position."""
    players = []
    for p in (sample or {}).get('players', []):
        entry = dict(
            name=p['name'],
            steam_id=p.get('id') or None,
            guid=player_book.guid(p['id']) if p.get('id') else None,
            x=round(p['x']),
            z=round(p['z']),
            where=place(p['x'], p['z']),
            health=round(p['health']),
            ping=p['ping'],
        )
        players.append(entry)
    return players


def matching(db, key, wanted, since):
    """Names and Steam IDs seen in the trail or actions that match `wanted`."""
    seen = db.execute(
        'SELECT DISTINCT name, steam FROM trail WHERE profile=? AND ts>=? '
        'UNION SELECT DISTINCT actor, steam FROM actions WHERE profile=? AND ts>=?',
        (key, since, key, since),
    ).fetchall()
    people = [dict(name=n or '', id=s or '') for n, s in seen]
    found = who(people, wanted)
    if not found:
        raise ValueError('No player by that name, Steam ID or GUID in the recorded period.')
    return {p['id'] for p in found if p['id']}, {p['name'] for p in found if p['name'] and not p['id']}


def trail(store, key, wanted, since):
    with store.lock, store.db() as db:
        ids, names = matching(db, key, wanted, since)
        rows = db.execute(
            'SELECT ts, name, steam, x, z, health FROM trail WHERE profile=? AND ts>=? AND (steam IN (%s) OR name IN (%s)) '
            'ORDER BY ts' % (','.join('?' * len(ids)) or "''", ','.join('?' * len(names)) or "''"),
            (key, since, *ids, *names),
        ).fetchall()
    points = [dict(ts=t, name=n, x=round(x), z=round(z), health=round(h)) for t, n, s, x, z, h in rows]
    # Thin a long trail to at most 120 points, keeping the newest.
    step = max(1, len(points) // 120)
    thinned = points[::-1][::step][::-1]
    moved = sum(((a['x'] - b['x']) ** 2 + (a['z'] - b['z']) ** 2) ** 0.5 for a, b in zip(points, points[1:]))
    last = points[-1] if points else None
    return dict(
        points=thinned,
        metres_moved=round(moved),
        last_seen=last and dict(**last, where=place(last['x'], last['z'])),
    )


def activity(store, key, wanted, since, limit=200):
    with store.lock, store.db() as db:
        ids, names = matching(db, key, wanted, since)
        rows = db.execute(
            'SELECT ts, type, actor, x, z, text, amount FROM actions WHERE profile=? AND ts>=? '
            'AND (steam IN (%s) OR actor IN (%s)) ORDER BY ts DESC LIMIT ?'
            % (','.join('?' * len(ids)) or "''", ','.join('?' * len(names)) or "''"),
            (key, since, *ids, *names, limit),
        ).fetchall()
    actions = [
        dict(
            ts=t,
            what=ACTION_NAMES.get(kind, kind.replace('_', ' ')),
            item=text,
            name=actor,
            where=place(x, z),
            **({'metres': round(amount)} if kind in ('player_kill', 'player_death') and amount > 1 else {}),
        )
        for t, kind, actor, x, z, text, amount in rows
    ]
    counts = {}
    for a in actions:
        counts[a['what']] = counts.get(a['what'], 0) + 1
    return dict(actions=actions, totals=counts)
