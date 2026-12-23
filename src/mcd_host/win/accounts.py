"""A Windows host acts as one account: the person who turned hosting on.

Windows has no way to act as another user without that user's password, so there is no account switching here."""
import ctypes
import getpass
import os

from ..util import ApiError


def self_name():
    return getpass.getuser()


default_account = self_name


def default_grant(user=None, root=True):
    """What a new device may act as when nobody chose: '*' (which also lets it manage devices)."""
    return '*' if root else self_name()


def home(name=None):
    from . import paths
    return paths.to_api(os.path.expanduser('~'))


def is_admin(name=None):
    """Whether the host itself runs with administrator rights (a switch in Settings, Hosting)."""
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def need_admin(name, what='do that'):
    if not is_admin():
        raise ApiError(403, 'Hosting on this PC runs without administrator rights, so it cannot %s. On the PC, turn on '
                            '"Allow administrator tasks" in the app under Settings, Hosting.' % what)


def can_docker(name):
    return True   # Docker Desktop's pipe has its own permissions


def can_read_logs(name):
    return True   # so does the event log


def _list(client):
    return [a.strip().casefold() for a in (client.get('accounts') or '*').split(',') if a.strip()]


def allowed(client, name):
    acc = _list(client)
    return '*' in acc or name.casefold() in acc


def allowed_list(client):
    return [self_name()] if allowed(client, self_name()) else []


def is_manager(client):
    return '*' in _list(client)


def resolve(client, wanted):
    me = self_name()
    name = (wanted or '').strip() or me
    if name.casefold() != me.casefold():
        raise ApiError(403, 'Hosting on this PC runs as %s, so it can only act as %s.' % (me, me))
    if not allowed(client, me):
        raise ApiError(403, 'This device may not act as %s on this PC. Pair it again.' % me)
    return me


def login_accounts():
    return [self_name()]


def account_view(name):
    return {'name': name, 'uid': 1000, 'full_name': '', 'home': home(), 'shell': 'PowerShell', 'groups': [],
            'admin': is_admin(), 'docker': can_docker(name), 'locked': False}


def account_name(p):
    return p


def _unsupported(*a, **kw):
    raise ApiError(400, 'Managing Windows accounts from another device is not supported. Use Settings on the PC.')


add_account = set_password = set_admin = set_docker = set_locked = delete_account = _unsupported


def can_manage_accounts():
    return False
