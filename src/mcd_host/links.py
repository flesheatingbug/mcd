"""mcd:// links, the same ones the relay and the Android app use (see relay/app/qrlink.py).

  mcd://host?a=<host:port>&f=<certificate sha-256, hex>&c=<one-time code>&n=<name>[&r=<relay url>]
      Pair one host. Without r the device reaches the host directly on the network.
  mcd://pair?r=<relay url>&c=<relay pairing code>
      Join a relay as a device.
  mcd://link?r=<relay url>&i=<request id>&k=<check code>
      A device waiting to be let in to a relay (a signed-in device approves it).
"""
import socket
import urllib.parse


def lan_ips():
    """This computer's address on the network (the one used to reach the outside)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('192.0.2.1', 9))  # no packet is sent; it only picks the outgoing address
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return ips


def host_address(listen):
    """host:port other devices should use, from the agent's listen address like 0.0.0.0:7420."""
    host, _, port = (listen or ':7420').rpartition(':')
    host = host.strip('[]')
    if host in ('', '0.0.0.0', '::'):
        ips = lan_ips()
        host = ips[0] if ips else socket.gethostname()
    return '%s:%s' % (host, port or '7420')


def make(kind, **params):
    return 'mcd://%s?%s' % (kind, urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, '')}))


def host_link(address, fingerprint, code, name, relay=None):
    return make('host', r=relay, a=address, f=fingerprint.replace(':', '').lower(), c=code, n=(name or '')[:40])


def parse(text):
    """-> (kind, {params}) or None for anything that is not an mcd:// link."""
    t = (text or '').strip()
    if not t.lower().startswith('mcd://'):
        return None
    u = urllib.parse.urlsplit(t)
    kind = (u.netloc or u.path.strip('/')).lower()
    q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
    need = {'host': ('a', 'f', 'c'), 'pair': ('r', 'c'), 'link': ('r', 'i', 'k')}.get(kind)
    if not need or any(not q.get(k) for k in need):
        return None
    return kind, q
