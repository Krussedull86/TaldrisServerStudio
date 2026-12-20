"""Find this network's public IPv4 address for DZSA, when the owner has not entered one."""

import ipaddress
import threading
import time
import urllib.request

# Two independent services. Each only sees the address the request comes from; nothing else is sent.
SERVICES = ('https://api.ipify.org', 'https://checkip.amazonaws.com')
KEEP = 10 * 60

_lock = threading.Lock()
_cache = {}


def ask(url, timeout=8):
    request = urllib.request.Request(url, headers={'User-Agent': 'ServerLab (public IP)'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read(64).decode('ascii', 'replace').strip()
    address = ipaddress.IPv4Address(text)
    if not address.is_global or address.is_multicast:
        raise ValueError('not a public address')
    return str(address)


def detect(fetch=ask, now=time.monotonic):
    """Return (address, previous). previous is the last different address found, or ''."""
    with _lock:
        if _cache.get('address') and now() - _cache['at'] < KEEP:
            return _cache['address'], ''
    found = []
    for url in SERVICES:
        try:
            found.append(fetch(url))
        except (OSError, ValueError):
            continue
    if not found:
        raise ValueError(
            'Could not find the public IPv4 address. Check the internet connection, '
            'or enter the address under Automation → DZSA Launcher.'
        )
    if len(set(found)) > 1:
        raise ValueError(
            'The public address looks different depending on the route ('
            + ', '.join(found)
            + '). This happens with VPN or two internet connections. Enter the server address by hand.'
        )
    with _lock:
        previous = _cache.get('address', '')
        _cache.update(address=found[0], at=now())
    return found[0], previous if previous != found[0] else ''


def forget():
    with _lock:
        _cache.clear()
