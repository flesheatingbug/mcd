"""System accounts: which ones exist, who may act as which, and what each account may administer."""
import grp
import os
import pwd

from .util import ApiError, have, run

ADMIN_GROUPS = ('sudo', 'wheel', 'admin')


def default_account():
    """The account the agent acts as unless a device picks another (set at install)."""
    name = os.environ.get('MCD_USER') or ''
    try:
        return pwd.getpwnam(name).pw_name
    except KeyError:
        return pwd.getpwuid(os.geteuid()).pw_name


def default_grant(user=None, root=True):
    """What a new device may act as when nobody chose."""
    return ','.join(dict.fromkeys([user or default_account()] + (['root'] if root else [])))


def home(name):
    return pwd.getpwnam(name).pw_dir


def account_name(p):
    return p.pw_name


def can_manage_accounts():
    return os.geteuid() == 0


def groups_of(name):
    try:
        pw = pwd.getpwnam(name)
    except KeyError:
        return []
    out = []
    for gid in os.getgrouplist(name, pw.pw_gid):
        try:
            out.append(grp.getgrgid(gid).gr_name)
        except KeyError:
            out.append(str(gid))
    return out


def is_admin(name):
    """root, or a member of sudo/wheel: like on a Debian desktop, they may manage the system."""
    return name == 'root' or any(g in ADMIN_GROUPS for g in groups_of(name))


def can_docker(name):
    return is_admin(name) or 'docker' in groups_of(name)


def can_read_logs(name):
    return is_admin(name) or bool({'adm', 'systemd-journal'} & set(groups_of(name)))


def _locked(name):
    try:
        with open('/etc/shadow') as f:
            for line in f:
                p = line.split(':')
                if p[0] == name:
                    return p[1].startswith('!') or p[1].startswith('*')
    except OSError:
        return None
    return None


def login_accounts():
    """root plus regular accounts (uid >= 1000) that have a real shell."""
    out = []
    for p in pwd.getpwall():
        if p.pw_uid == 0 or (1000 <= p.pw_uid < 60000 and 'nologin' not in p.pw_shell and not p.pw_shell.endswith('/false')):
            out.append(p)
    return sorted(out, key=lambda p: (p.pw_uid != 0, p.pw_uid))


def account_view(p):
    g = groups_of(p.pw_name)
    return {'name': p.pw_name, 'uid': p.pw_uid, 'full_name': p.pw_gecos.split(',')[0], 'home': p.pw_dir,
            'shell': p.pw_shell, 'groups': g, 'admin': p.pw_uid == 0 or any(x in ADMIN_GROUPS for x in g),
            'docker': 'docker' in g, 'locked': _locked(p.pw_name)}


def allowed(client, name):
    acc = (client.get('accounts') or '*').split(',')
    return '*' in acc or name in acc


def allowed_list(client):
    acc = [a for a in (client.get('accounts') or '*').split(',') if a]
    if '*' in acc:
        return [p.pw_name for p in login_accounts()]
    return [a for a in acc if _exists(a)]


def _exists(name):
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def is_manager(client):
    """A device that may act as root can also manage other devices and make pairing codes."""
    return allowed(client, 'root')


def resolve(client, wanted):
    """The account this request acts as."""
    name = (wanted or '').strip()
    if not name:
        lst = allowed_list(client)
        d = default_account()
        name = d if (d in lst or allowed(client, d)) else (lst[0] if lst else d)
    if not _exists(name):
        raise ApiError(404, 'There is no account called %s on this host.' % name)
    if not allowed(client, name):
        raise ApiError(403, 'This device may not act as %s. On the host: mcd host allow <device id> %s' % (name, name))
    if os.geteuid() != 0 and name != self_name():
        raise ApiError(403, 'The agent runs as %s, not root, so it can only act as %s. Reinstall it with install.sh.' % (self_name(), self_name()))
    return name


def need_admin(name, what='do that'):
    if not is_admin(name):
        raise ApiError(403, 'Only root or a member of the sudo group can %s. Switch account in the top bar.' % what)


# ---------------------------------------------------------------- managing accounts (runs as root)
NAME_OK = __import__('re').compile(r'^[a-z_][a-z0-9_-]{0,31}$')


def _need(cmd):
    if not have(cmd):
        raise ApiError(500, '%s is not installed on the host.' % cmd)


def _r(cmd, input=None):
    code, out, err = run(cmd, timeout=60, input=input)
    if code != 0:
        raise ApiError(400, (err or out).strip() or 'Command failed: %s' % ' '.join(cmd))


def admin_group():
    for g in ADMIN_GROUPS:
        try:
            grp.getgrnam(g)
            return g
        except KeyError:
            continue
    raise ApiError(500, 'This host has no sudo or wheel group.')


def add_account(name, full_name='', password='', admin=False):
    if not NAME_OK.match(name or ''):
        raise ApiError(400, 'Account names are lower case letters, digits, - and _, starting with a letter.')
    if _exists(name):
        raise ApiError(409, 'An account called %s already exists.' % name)
    _need('useradd')
    _r(['useradd', '-m', '-s', '/bin/bash', '-c', (full_name or '')[:60].replace(':', ''), name])
    if password:
        set_password(name, password)
    if admin:
        set_admin(name, True)
    return account_view(pwd.getpwnam(name))


def set_password(name, password):
    if not _exists(name):
        raise ApiError(404, 'No such account.')
    if not password or len(password) < 4 or '\n' in password or ':' in name:
        raise ApiError(400, 'Choose a longer password.')
    _r(['chpasswd'], input='%s:%s\n' % (name, password))


def set_admin(name, on):
    if name == 'root':
        raise ApiError(400, 'root is always an administrator.')
    g = admin_group()
    _r(['gpasswd', '-a' if on else '-d', name, g])


def set_docker(name, on):
    try:
        grp.getgrnam('docker')
    except KeyError:
        raise ApiError(404, 'Docker is not installed (there is no docker group).')
    _r(['gpasswd', '-a' if on else '-d', name, 'docker'])


def set_locked(name, on):
    _r(['usermod', '-L' if on else '-U', name])


def delete_account(name, remove_home=False):
    if name == 'root' or name == default_account():
        raise ApiError(400, 'Refusing to delete %s.' % name)
    _r(['userdel'] + (['-r'] if remove_home else []) + [name])


def self_name():
    return pwd.getpwuid(os.geteuid()).pw_name
