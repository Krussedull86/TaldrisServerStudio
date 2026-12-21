"""In-game admin actions an AI assistant may ask for, each after the owner said yes.

Only the commands below cross the boundary, every argument is checked here, and
each one is written to the ServerLab log with the device that asked.
"""

import re

COMMANDS = ('time', 'weather', 'spawn', 'horde', 'teleport', 'heal', 'say', 'kick', 'ban', 'game')
# Event and game-master commands of the ServerLab server mod, passed on as written with one line of
# arguments. Everything here only touches the game world (no files, no accounts, no RCon).
GAME = tuple(
    (
        'overcast fog rain time spawn spawn_look build camp give kit heal teleport roof nudge look surface '
        'godmode ammo horde horde_route horde_ahead horde_target horde_look horde_forward horde_marks '
        'horde_speed horde_clear horde_status mark mark_clear hardcore zombies ai_spawn ai_patrol ai_clear '
        'ai_status ai_rule convoy'
    ).split()
)
CLASS = re.compile(r'[A-Za-z][A-Za-z0-9_]{1,63}')
WEATHER = ('overcast', 'fog', 'rain')


def text(value, field, longest, empty=False):
    if not isinstance(value, str) or not value.isprintable() or len(value) > longest:
        raise ValueError(f'{field} must be one line of up to {longest} characters.')
    value = ' '.join(value.split())
    if not value and not empty:
        raise ValueError(f'{field} is missing.')
    return value


def number(value, field, low, high, whole=False):
    if type(value) is bool or type(value) not in ((int,) if whole else (int, float)) or not low <= value <= high:
        raise ValueError(f'{field} must be a {"whole " if whole else ""}number from {low} to {high}.')
    return value


def check(body):
    """The command and its arguments from the assistant, checked and normalised."""
    command = body.get('command')
    if command not in COMMANDS:
        raise ValueError('Unknown admin command. Allowed: ' + ', '.join(COMMANDS))
    params = dict(command=command)
    if command in ('spawn', 'horde', 'teleport', 'heal', 'kick', 'ban'):
        params['player'] = text(body.get('player'), 'player', 64)
    if command == 'time':
        params['hour'] = number(body.get('hour'), 'hour', 0, 23, True)
    elif command == 'weather':
        for key in WEATHER:
            if body.get(key) is not None:
                params[key] = round(float(number(body[key], key, 0, 1)), 2)
        if len(params) == 1:
            raise ValueError('Give overcast, fog or rain (0 to 1).')
    elif command == 'spawn':
        item = body.get('item')
        if not isinstance(item, str) or not CLASS.fullmatch(item):
            raise ValueError('item must be a game class name, like MediumTent or ZmbM_CitizenASkinny_Brown.')
        params['item'] = item
    elif command == 'horde':
        params['count'] = number(body.get('count', 10), 'count', 1, 30, True)
    elif command == 'teleport':
        if body.get('to_player'):
            params['to_player'] = text(body['to_player'], 'to_player', 64)
        else:
            params['x'] = round(number(body.get('x'), 'x', 0, 25000))
            params['z'] = round(number(body.get('z'), 'z', 0, 25000))
    elif command == 'say':
        params['message'] = text(body.get('message'), 'message', 240)
    elif command == 'game':
        if body.get('name') not in GAME:
            raise ValueError('Unknown game command. Allowed: ' + ', '.join(GAME))
        params['name'] = body['name']
        params['argument'] = text(body.get('argument', ''), 'argument', 200, True)
    elif command in ('kick', 'ban'):
        params['reason'] = text(body.get('reason', ''), 'reason', 80, True) or 'Administrator action'
        if command == 'ban':
            params['minutes'] = number(body.get('minutes', 0), 'minutes', 0, 525600, True)
    return params


def describe(params):
    """One line for the log: what was asked, never more than the checked values."""
    return ' '.join(f'{k}={v}' for k, v in params.items() if k != 'command')


def one(found, wanted):
    if len(found) == 1:
        return found[0]
    if not found:
        raise ValueError(f'No player called "{wanted}" is on the server now.')
    raise ValueError(f'More than one player matches "{wanted}": ' + ', '.join(f['name'] for f in found[:5]))


def find(rows, wanted, key='name'):
    """One online player by exact name, Steam ID or GUID, else by a unique part of the name."""
    want = wanted.casefold()
    exact = [r for r in rows if want in {str(r.get(key, '')).casefold(), str(r.get('guid') or '').casefold()}]
    exact = exact or [r for r in rows if str(r.get('steam_id') or '') == wanted]
    return one(exact or [r for r in rows if want in str(r.get(key, '')).casefold()], wanted)


def run(engine, p, params, by):
    """Carries out one checked command on a running server and returns the answer."""
    from mod_bridge import send
    from player_book import parse_players

    if not engine.manager.running(p):
        raise ValueError('The server is not running.')
    command = params['command']
    if command == 'say':
        return engine.rcon(p, 'say -1 ' + params['message']) or 'Message sent.'
    if command in ('kick', 'ban'):
        target = find(parse_players(engine.rcon(p, 'players')), params['player'])
        if command == 'kick':
            engine.rcon(p, f'kick {target["slot"]} {params["reason"]}')
            return target['name'] + ' was kicked.'
        number_ = engine.players.add_ban(
            target['guid'], params['reason'], params['minutes'], [p['id']], by, target['name']
        )
        return f'{target["name"]} banned (ban #{number_}).\n' + engine.sync_bans([p['id']])

    def mod(name, argument):
        return send(p, engine.analytics.status(p).get('sample'), name, argument)

    if command == 'game':
        return mod(params['name'], params['argument'])
    if command == 'time':
        return mod('time', str(params['hour']))
    if command == 'weather':
        return '\n'.join(mod(k, str(params[k])) for k in WEATHER if k in params)
    if command == 'spawn':
        return mod('spawn', params['item'] + ' ' + params['player'])
    if command == 'horde':
        return mod('horde', f'{params["count"]} {params["player"]}')
    if command == 'heal':
        return mod('heal', params['player'])
    if 'to_player' in params:
        import player_tracking

        sample = engine.analytics.status(p).get('sample')
        target = find(player_tracking.now_online(sample), params['to_player'])
        params = dict(params, x=target['x'], z=target['z'])
    return mod('teleport', f'{params["x"]} {params["z"]} {params["player"]}')
