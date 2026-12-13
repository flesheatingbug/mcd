"""Installed and upgradable packages, plus install/remove/upgrade as jobs. apt (Debian) and pacman (Arch)."""
import re

from . import jobs
from .util import ApiError, have, privileged, run

PKG = re.compile(r'^[A-Za-z0-9.+_:\-]+$')


def manager():
    if have('dpkg-query') and have('apt-get'):
        return 'apt'
    if have('pacman'):
        return 'pacman'
    return None


def _need():
    m = manager()
    if not m:
        raise ApiError(404, 'No supported package manager on this host.')
    return m


def installed():
    m = _need()
    out = []
    if m == 'apt':
        code, txt, err = run(['dpkg-query', '-W', '-f=${db:Status-Abbrev}\t${Package}\t${Version}\t${Installed-Size}\t${binary:Summary}\n'], timeout=60)
        for line in txt.splitlines():
            p = line.split('\t')
            if len(p) == 5 and p[0].startswith('ii'):
                out.append({'name': p[1], 'version': p[2], 'size': int(p[3] or 0) * 1024, 'summary': p[4]})
    else:
        code, txt, err = run(['pacman', '-Q', '-i'], timeout=60)
        cur = {}
        for line in txt.splitlines() + ['']:
            if not line.strip():
                if cur:
                    out.append({'name': cur.get('Name'), 'version': cur.get('Version'), 'size': 0, 'summary': cur.get('Description', '')})
                cur = {}
                continue
            k, _, v = line.partition(':')
            cur[k.strip()] = v.strip()
    return {'manager': m, 'packages': out}


def upgradable():
    m = _need()
    out = []
    if m == 'apt':
        _, txt, _ = run(['apt', 'list', '--upgradable'], timeout=60)
        for line in txt.splitlines():
            mm = re.match(r'^([^/]+)/\S+\s+(\S+)\s+\S+\s+\[upgradable from: ([^\]]+)\]', line)
            if mm:
                out.append({'name': mm.group(1), 'new': mm.group(2), 'old': mm.group(3)})
    else:
        _, txt, _ = run(['pacman', '-Qu'], timeout=60)
        for line in txt.splitlines():
            p = line.split()
            if len(p) >= 4:
                out.append({'name': p[0], 'old': p[1], 'new': p[3]})
    return {'manager': m, 'packages': out}


def search(q):
    m = _need()
    q = (q or '').strip()
    if not q or len(q) > 80:
        raise ApiError(400, 'Type something to search for.')
    out = []
    if m == 'apt':
        _, txt, _ = run(['apt-cache', 'search', '--', q], timeout=60)
        for line in txt.splitlines()[:300]:
            n, _, s = line.partition(' - ')
            out.append({'name': n, 'summary': s})
    else:
        _, txt, _ = run(['pacman', '-Ss', '--', q], timeout=60)
        lines = txt.splitlines()
        for i in range(0, len(lines) - 1, 2):
            n = lines[i].split()[0].split('/')[-1]
            out.append({'name': n, 'summary': lines[i + 1].strip()})
    return {'manager': m, 'packages': out}


def act(action, names=()):
    m = _need()
    names = [n for n in names if isinstance(n, str)]
    if any(not PKG.match(n) for n in names):
        raise ApiError(400, 'Not a valid package name.')
    env = {'DEBIAN_FRONTEND': 'noninteractive'}
    if m == 'apt':
        cmds = {'install': ['apt-get', '-y', 'install'], 'remove': ['apt-get', '-y', 'remove'],
                'refresh': ['apt-get', 'update'], 'upgrade': ['apt-get', '-y', 'upgrade']}
    else:
        cmds = {'install': ['pacman', '-S', '--noconfirm', '--needed'], 'remove': ['pacman', '-R', '--noconfirm'],
                'refresh': ['pacman', '-Sy'], 'upgrade': ['pacman', '-Syu', '--noconfirm']}
    if action not in cmds:
        raise ApiError(400, 'Unknown package action.')
    if action in ('install', 'remove') and not names:
        raise ApiError(400, 'Choose at least one package.')
    cmd = privileged(cmds[action] + (names if action in ('install', 'remove') else []))
    title = '%s %s' % (action.capitalize(), ' '.join(names)) if names else action.capitalize()
    return jobs.start(title, cmd, env)
