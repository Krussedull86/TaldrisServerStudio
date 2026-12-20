"""Player log and ban list, kept on this PC only.

The player log is built from BattlEye's RCon player list: who joined, when they left, their names and addresses
over time. The ban list is ServerLab's own; it is written to BattlEye's bans.txt (GUID and IP) and DayZ's ban.txt
(player ID), where the server enforces it. A Steam ID is turned into both, since BattlEye and DayZ derive their IDs
from it.
"""

import base64
import hashlib
import ipaddress
import json
import os
import re
import sqlite3
import struct
import threading
import time
from contextlib import contextmanager
from pathlib import Path

KEEP_DAYS = 180
MANAGED = 'ServerLab'
PLAYER_ROW = re.compile(
    r'^\s*(\d+)\s+(\d{1,3}(?:\.\d{1,3}){3}):(\d+)\s+(-?\d+)\s+([0-9a-fA-F]{32}|-)\((?:OK|\?)\)\s+(.*?)\s*$'
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS players(guid TEXT PRIMARY KEY, first REAL, last REAL, seconds REAL, name TEXT, ip TEXT,
    sessions INTEGER);
CREATE TABLE IF NOT EXISTS names(guid TEXT, name TEXT, first REAL, last REAL, PRIMARY KEY(guid, name));
CREATE TABLE IF NOT EXISTS addresses(guid TEXT, ip TEXT, first REAL, last REAL, PRIMARY KEY(guid, ip));
CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, server TEXT, guid TEXT, name TEXT, ip TEXT, start REAL,
    seen REAL, end REAL);
CREATE INDEX IF NOT EXISTS sessions_open ON sessions(server, end);
CREATE INDEX IF NOT EXISTS sessions_guid ON sessions(guid, start);
CREATE TABLE IF NOT EXISTS bans(id INTEGER PRIMARY KEY, kind TEXT, value TEXT, reason TEXT, by TEXT, created REAL,
    expires REAL, servers TEXT, name TEXT, removed REAL, removed_by TEXT);
"""


# ---------------------------------------------------------------- identities


def guid(steam64):
    """BattlEye GUID: MD5 of 'BE' and the 64-bit Steam ID in little-endian order."""
    return hashlib.md5(b'BE' + struct.pack('<Q', int(steam64))).hexdigest()


def dayz_id(steam64):
    """The 44-character player ID in DayZ admin logs and ban.txt."""
    return base64.urlsafe_b64encode(hashlib.sha256(str(int(steam64)).encode()).digest()).decode()


def kind_of(value):
    value = str(value).strip()
    if re.fullmatch(r'7656119\d{10}', value):
        return 'steam64'
    if re.fullmatch(r'[0-9a-fA-F]{32}', value):
        return 'guid'
    if re.fullmatch(r'[A-Za-z0-9_+/-]{43}=', value):
        return 'dayz_id'
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise ValueError('Not a Steam ID (17 digits), BattlEye GUID (32 hex), DayZ ID (44 characters) or IP address.')
    if address.version != 4:
        raise ValueError('BattlEye bans IPv4 addresses only.')
    return 'ip'


def normal(kind, value):
    value = str(value).strip()
    return value.lower() if kind == 'guid' else value


def parse_players(text):
    """Rows of BattlEye's 'players' answer. Players still verifying have no GUID yet and are skipped."""
    rows = []
    for line in str(text).splitlines():
        m = PLAYER_ROW.match(line)
        if not m or m.group(5) == '-':
            continue
        name = re.sub(r'\s*\(Lobby\)$', '', m.group(6))[:64]
        rows.append(dict(slot=int(m.group(1)), ip=m.group(2), ping=int(m.group(4)), guid=m.group(5).lower(), name=name))
    return rows


def write_whole(path, text):
    path = Path(path)
    backup = path.with_name(path.name + '.before-serverlab')
    if path.exists() and not backup.exists():
        backup.write_bytes(path.read_bytes())
    temp = path.with_name(path.name + '.serverlab-tmp')
    temp.write_text(text, 'utf-8', newline='\r\n')
    os.replace(temp, path)


# ---------------------------------------------------------------- store


class PlayerBook:
    def __init__(self, home):
        self.path = Path(home) / 'players.sqlite'
        self.lock = threading.RLock()
        self.online = {}  # server id -> latest RCon rows, for kicking a player who was just banned
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=5)
        try:
            with con:
                yield con
        finally:
            con.close()

    # ------------------------------------------------------------ player log

    def record(self, server, rows, now=None):
        """One RCon player list for one running server. Opens and closes sessions; returns (joined, left)."""
        now = time.time() if now is None else now
        rows = [r for r in rows if r.get('guid')]
        self.online[server] = rows
        here = {r['guid']: r for r in rows}
        with self.lock, self.db() as db:
            open_ = {
                g: (i, start)
                for i, g, start in db.execute(
                    'SELECT id,guid,start FROM sessions WHERE server=? AND end IS NULL', (server,)
                )
            }
            left = [g for g in open_ if g not in here]
            for g in left:
                self._close(db, open_[g][0], g)
            joined = []
            for g, r in here.items():
                if g in open_:
                    db.execute(
                        'UPDATE sessions SET seen=?,name=?,ip=? WHERE id=?', (now, r['name'], r['ip'], open_[g][0])
                    )
                else:
                    joined.append(g)
                    db.execute(
                        'INSERT INTO sessions(server,guid,name,ip,start,seen) VALUES(?,?,?,?,?,?)',
                        (server, g, r['name'], r['ip'], now, now),
                    )
                db.execute(
                    'INSERT INTO players VALUES(?,?,?,0,?,?,0) ON CONFLICT(guid) DO UPDATE SET last=?,name=?,ip=?',
                    (g, now, now, r['name'], r['ip'], now, r['name'], r['ip']),
                )
                if g in joined:
                    db.execute('UPDATE players SET sessions=sessions+1 WHERE guid=?', (g,))
                db.execute(
                    'INSERT INTO names VALUES(?,?,?,?) ON CONFLICT(guid,name) DO UPDATE SET last=?',
                    (g, r['name'], now, now, now),
                )
                db.execute(
                    'INSERT INTO addresses VALUES(?,?,?,?) ON CONFLICT(guid,ip) DO UPDATE SET last=?',
                    (g, r['ip'], now, now, now),
                )
        return joined, left

    def _close(self, db, session, g):
        # A session ends when the player was last seen; time between two polls is not counted twice.
        start, seen = db.execute('SELECT start,seen FROM sessions WHERE id=?', (session,)).fetchone()
        db.execute('UPDATE sessions SET end=? WHERE id=?', (seen, session))
        db.execute('UPDATE players SET seconds=seconds+? WHERE guid=?', (max(0, seen - start), g))

    def stopped(self, server):
        """The server is not running: every open session on it ends."""
        self.online.pop(server, None)
        with self.lock, self.db() as db:
            for i, g in db.execute('SELECT id,guid FROM sessions WHERE server=? AND end IS NULL', (server,)).fetchall():
                self._close(db, i, g)

    def prune(self, now=None, days=KEEP_DAYS):
        cutoff = (time.time() if now is None else now) - days * 86400
        with self.lock, self.db() as db:
            db.execute('DELETE FROM sessions WHERE end IS NOT NULL AND end<?', (cutoff,))
            db.execute('DELETE FROM addresses WHERE last<?', (cutoff,))
            db.execute('DELETE FROM names WHERE last<?', (cutoff,))
            # A player with an active ban is kept, so the ban still has a name.
            db.execute(
                'DELETE FROM players WHERE last<? AND guid NOT IN (SELECT value FROM bans WHERE removed IS NULL)',
                (cutoff,),
            )

    def search(self, text='', limit=200):
        text = str(text).strip()
        with self.lock, self.db() as db:
            if not text:
                rows = db.execute('SELECT * FROM players ORDER BY last DESC LIMIT ?', (limit,)).fetchall()
            else:
                keys = {text.lower()}
                try:
                    kind = kind_of(text)
                    if kind == 'steam64':
                        keys.add(guid(text))
                except ValueError:
                    pass
                like = '%' + text.replace('%', '').replace('_', '') + '%'
                rows = db.execute(
                    """SELECT * FROM players WHERE guid IN (%s) OR guid IN (SELECT guid FROM names WHERE name LIKE ?)
                    OR guid IN (SELECT guid FROM addresses WHERE ip=?) ORDER BY last DESC LIMIT ?"""
                    % ','.join('?' * len(keys)),
                    (*keys, like, text, limit),
                ).fetchall()
            online = {r['guid'] for rows_ in self.online.values() for r in rows_}
            banned = self.banned_players(db)
        return [
            dict(
                guid=g, first=f, last=last, seconds=s, name=n, ip=ip, sessions=c, online=g in online, banned=g in banned
            )
            for g, f, last, s, n, ip, c in rows
        ]

    def detail(self, g):
        g = normal('guid', g)
        with self.lock, self.db() as db:
            row = db.execute('SELECT * FROM players WHERE guid=?', (g,)).fetchone()
            if not row:
                raise ValueError('No player with that GUID in the log.')
            names = db.execute('SELECT name,first,last FROM names WHERE guid=? ORDER BY last DESC', (g,)).fetchall()
            ips = db.execute('SELECT ip,first,last FROM addresses WHERE guid=? ORDER BY last DESC', (g,)).fetchall()
            sessions = db.execute(
                'SELECT server,name,ip,start,COALESCE(end,seen),end IS NULL FROM sessions WHERE guid=? ORDER BY start DESC LIMIT 100',
                (g,),
            ).fetchall()
            ip_values = [x[0] for x in ips]
            bans = db.execute(
                'SELECT * FROM bans WHERE value=? OR value IN (%s) ORDER BY created DESC'
                % ','.join('?' * len(ip_values))
                if ip_values
                else 'SELECT * FROM bans WHERE value=? ORDER BY created DESC',
                (g, *ip_values),
            ).fetchall()
            # Others seen on the same addresses: often the same person on another account.
            shared = db.execute(
                'SELECT DISTINCT a.guid,p.name FROM addresses a JOIN players p ON p.guid=a.guid '
                'WHERE a.ip IN (SELECT ip FROM addresses WHERE guid=?) AND a.guid<>? LIMIT 20',
                (g, g),
            ).fetchall()
        return dict(
            guid=g,
            first=row[1],
            last=row[2],
            seconds=row[3],
            name=row[4],
            ip=row[5],
            sessions_count=row[6],
            names=[dict(name=n, first=f, last=last) for n, f, last in names],
            addresses=[dict(ip=i, first=f, last=last) for i, f, last in ips],
            sessions=[dict(server=s, name=n, ip=i, start=a, end=b, online=bool(o)) for s, n, i, a, b, o in sessions],
            bans=[self._ban(b) for b in bans],
            same_address=[dict(guid=x, name=n) for x, n in shared],
        )

    # ------------------------------------------------------------ bans

    @staticmethod
    def _ban(row):
        i, kind, value, reason, by, created, expires, servers, name, removed, removed_by = row
        return dict(
            id=i,
            kind=kind,
            value=value,
            reason=reason,
            by=by,
            created=created,
            expires=expires,
            servers=json.loads(servers),
            name=name,
            removed=removed,
            removed_by=removed_by,
        )

    def banned_players(self, db):
        now = time.time()
        values = set()
        for kind, value in db.execute(
            'SELECT kind,value FROM bans WHERE removed IS NULL AND (expires IS NULL OR expires>?)', (now,)
        ):
            values.add(guid(value) if kind == 'steam64' else value)
        return values

    def bans(self, include_removed=False):
        with self.lock, self.db() as db:
            rows = db.execute(
                'SELECT * FROM bans' + ('' if include_removed else ' WHERE removed IS NULL') + ' ORDER BY created DESC'
            ).fetchall()
        return [self._ban(r) for r in rows]

    def add_ban(self, value, reason='', minutes=0, servers='*', by='ServerLab', name='', now=None):
        now = time.time() if now is None else now
        kind = kind_of(value)
        value = normal(kind, value)
        reason = ' '.join(str(reason).split())[:200] or 'Banned'
        if type(minutes) is not int or minutes < 0:
            raise ValueError('Minutes must be 0 (permanent) or more.')
        if servers != '*' and (
            not isinstance(servers, list) or not servers or not all(isinstance(s, str) for s in servers)
        ):
            raise ValueError('Choose all servers or a list of servers.')
        with self.lock, self.db() as db:
            if not name and kind == 'guid':
                found = db.execute('SELECT name FROM players WHERE guid=?', (value,)).fetchone()
                name = found[0] if found else ''
            if db.execute('SELECT 1 FROM bans WHERE value=? AND removed IS NULL', (value,)).fetchone():
                raise ValueError('This ' + kind + ' is already banned. Remove the old ban first to change it.')
            cur = db.execute(
                'INSERT INTO bans(kind,value,reason,by,created,expires,servers,name) VALUES(?,?,?,?,?,?,?,?)',
                (
                    kind,
                    value,
                    reason,
                    str(by)[:60],
                    now,
                    now + minutes * 60 if minutes else None,
                    json.dumps(servers),
                    str(name)[:64],
                ),
            )
            return cur.lastrowid

    def remove_ban(self, ban, by='ServerLab', now=None):
        with self.lock, self.db() as db:
            changed = db.execute(
                'UPDATE bans SET removed=?,removed_by=? WHERE id=? AND removed IS NULL',
                (time.time() if now is None else now, str(by)[:60], int(ban)),
            ).rowcount
        if not changed:
            raise ValueError('No active ban with that number.')

    def expire(self, now=None):
        """Marks bans whose time ran out. Returns True when something changed, so files can be rewritten."""
        now = time.time() if now is None else now
        with self.lock, self.db() as db:
            return bool(
                db.execute(
                    "UPDATE bans SET removed=expires,removed_by='expired' WHERE removed IS NULL AND expires<=?", (now,)
                ).rowcount
            )

    def import_text(self, text, servers='*', by='import', reason=''):
        """BattlEye bans.txt, DayZ ban.txt, or one ID or address per line. Returns (added, skipped)."""
        added = skipped = 0
        now = time.time()
        for line in str(text).splitlines():
            line = line.strip()
            if not line or line.startswith(('//', '#', ';')):
                continue
            parts = line.split(None, 2)
            minutes = 0
            why = reason
            if len(parts) >= 2 and re.fullmatch(r'-?\d+', parts[1]):
                expiry = int(parts[1])  # BattlEye: expiry as Unix time, -1 for permanent
                if 0 < expiry <= now:
                    skipped += 1
                    continue
                minutes = max(1, int((expiry - now) / 60)) if expiry > 0 else 0
                why = parts[2] if len(parts) > 2 else reason
            elif len(parts) >= 2:
                why = line.split(None, 1)[1]
            try:
                self.add_ban(parts[0], why or 'Imported', minutes, servers, by)
                added += 1
            except ValueError:
                skipped += 1
        return added, skipped

    def export(self, form='json'):
        active = [b for b in self.bans() if not b['expires'] or b['expires'] > time.time()]
        if form == 'json':
            return json.dumps(dict(format='serverlab-bans', version=1, bans=active), indent=2, ensure_ascii=False)
        if form == 'battleye':
            return ''.join(f'{v} {e} {r}\n' for v, e, r in self.battleye_lines(active))
        if form == 'dayz':
            return ''.join(v + '\n' for v in self.dayz_ids(active))
        raise ValueError('Choose json, battleye or dayz.')

    @staticmethod
    def battleye_lines(bans):
        for b in bans:
            value = guid(b['value']) if b['kind'] == 'steam64' else b['value']
            if b['kind'] in ('steam64', 'guid', 'ip'):
                yield value, int(b['expires']) if b['expires'] else -1, f'{b["reason"]} ({MANAGED} #{b["id"]})'

    @staticmethod
    def dayz_ids(bans):
        for b in bans:
            if b['kind'] == 'steam64':
                yield dayz_id(b['value'])
            elif b['kind'] == 'dayz_id':
                yield b['value']

    # ------------------------------------------------------------ files the server reads

    def managed_values(self):
        """Every value ServerLab ever banned, so a removed ban is also taken out of the files."""
        be, dz = set(), set()
        with self.lock, self.db() as db:
            for kind, value in db.execute('SELECT kind,value FROM bans'):
                if kind == 'steam64':
                    be.add(guid(value))
                    dz.add(dayz_id(value))
                elif kind == 'dayz_id':
                    dz.add(value)
                else:
                    be.add(value.lower())
        return be, dz

    def for_server(self, server):
        now = time.time()
        return [
            b
            for b in self.bans()
            if (b['servers'] == '*' or server in b['servers']) and (not b['expires'] or b['expires'] > now)
        ]

    def write_files(self, server, battleye_folder, root):
        """Rewrites ServerLab's lines in bans.txt and ban.txt. Lines ServerLab did not write are kept."""
        active = self.for_server(server)
        be, dz = self.managed_values()
        path = Path(battleye_folder) / 'bans.txt'
        old = path.read_text('utf-8', 'replace').splitlines() if path.exists() else []
        keep = [x for x in old if not x.strip() or x.split()[0].lower() not in be]
        lines = [f'{v} {e} {r}' for v, e, r in self.battleye_lines(active)]
        write_whole(path, '\n'.join([x for x in keep if x.strip()] + lines) + '\n')
        path = Path(root) / 'ban.txt'
        old = path.read_text('utf-8-sig', 'replace').splitlines() if path.exists() else []
        keep = [x for x in old if x.strip() not in dz]
        ids = list(dict.fromkeys(self.dayz_ids(active)))
        write_whole(path, '\n'.join(keep + ids) + '\n')
        return dict(battleye=len(lines), dayz=len(ids))

    def to_kick(self, server):
        """Players on the server now who match an active ban on it."""
        active = self.for_server(server)
        values = {guid(b['value']) if b['kind'] == 'steam64' else b['value'] for b in active}
        reasons = {(guid(b['value']) if b['kind'] == 'steam64' else b['value']): b['reason'] for b in active}
        return [
            (r['slot'], reasons.get(r['guid']) or reasons.get(r['ip']))
            for r in self.online.get(server, [])
            if r['guid'] in values or r['ip'] in values
        ]
