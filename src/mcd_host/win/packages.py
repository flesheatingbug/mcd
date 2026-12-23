"""Installed programs and updates through winget, the package manager that comes with Windows.

winget prints tables for people, so they are read by the position of the column heads (the heads are translated,
the order is not). Without winget, the installed programs still come from the registry, to look at only."""
import re
import shutil

from .. import jobs
from ..util import ApiError, run

# winget ids, also of programs it did not install: ARP\Machine\X64\{GUID}, MSIX\Name_1.0_x64__abc
PKG = re.compile(r'^[\w.+{}(\\][\w.+\-{}()\\ &,\'!@#~\[\]]*$')
_ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
_QUIET = ['--accept-source-agreements', '--disable-interactivity']
_UNINSTALL = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'


def manager():
    return 'winget' if shutil.which('winget') else 'windows'


def _need():
    exe = shutil.which('winget')
    if not exe:
        raise ApiError(404, 'winget is not available on this PC. Install "App Installer" from the Microsoft Store.')
    return exe


def _clean(line):
    """What is left of a line after the spinner and progress bar drew over it."""
    line = _ANSI.sub('', line).rstrip('\r\n').split('\r')[-1].rstrip()
    if not line.strip(' -\\|/') and not re.match(r'^-{5,}$', line.strip()):
        return ''
    return '' if any(c in line for c in '█▒') else line


def _job_line(line):
    line = _clean(line)
    return line + '\n' if line else ''


def _columns(head, rows):
    """Where the columns start: at a word of the head that has a gap before it, and something under it, in the rows.
    (A translated head can be two words, and the gap between two heads can be one space.)"""
    out = []
    for m in re.finditer(r'\S+', head):
        s = m.start()
        if s == 0 or (all(not r[s - 1:s].strip() for r in rows) and any(r[s:s + 1].strip() for r in rows)):
            out.append(s)
    return out


def parse(text):
    """The rows of every table in winget's output, as lists of cells. A row is padded, so it has a wide gap
    somewhere; the sentences around a table, like "3 upgrades available.", do not."""
    lines = [_clean(x) for x in text.split('\n')]
    rules = [i for i, x in enumerate(lines) if i and re.match(r'^-{5,}$', x)]
    out = []
    for n, i in enumerate(rules):
        end = rules[n + 1] - 1 if n + 1 < len(rules) else len(lines)
        rows = [x for x in lines[i + 1:end] if '  ' in x.strip()]
        starts = _columns(lines[i - 1], rows)
        for r in rows:
            cells = [r[a:b].strip() for a, b in zip(starts, starts[1:] + [None])]
            if len(cells) >= 3 and cells[1]:
                out.append(cells + [''] * (4 - len(cells)))
    return out


def _winget(*args, timeout=90):
    code, out, err = run([_need(), *args, *_QUIET], timeout=timeout, encoding='utf-8')
    return code, out


def _registry():
    """[{'id' (as winget names it), 'name', 'version', 'size', 'publisher'}] of the programs in Settings, Apps."""
    import winreg
    out = []
    for root, view, prefix in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY, 'ARP\\Machine\\X64\\'),
                               (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY, 'ARP\\Machine\\X86\\'),
                               (winreg.HKEY_CURRENT_USER, 0, 'ARP\\User\\X64\\')):
        try:
            base = winreg.OpenKey(root, _UNINSTALL, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with base:
            for i in range(winreg.QueryInfoKey(base)[0]):
                try:
                    key = winreg.EnumKey(base, i)
                    with winreg.OpenKey(base, key) as k:
                        v = {}
                        for n in ('DisplayName', 'DisplayVersion', 'EstimatedSize', 'Publisher', 'SystemComponent', 'ParentKeyName'):
                            try:
                                v[n] = winreg.QueryValueEx(k, n)[0]
                            except OSError:
                                pass
                except OSError:
                    continue
                if v.get('DisplayName') and not v.get('SystemComponent') and not v.get('ParentKeyName'):
                    size = v.get('EstimatedSize')
                    out.append({'id': prefix + key, 'name': str(v['DisplayName']).strip(), 'version': str(v.get('DisplayVersion', '')),
                                'size': size * 1024 if isinstance(size, int) else 0, 'publisher': str(v.get('Publisher', ''))})
    return out


def complete(cut, wholes):
    """winget shortens long cells with an ellipsis. The one whole value that starts the same, or the cell as it is."""
    if not cut.endswith('…'):
        return cut
    found = {w for w in wholes if w.startswith(cut[:-1])}
    return found.pop() if len(found) == 1 else cut


def installed():
    reg = _registry()
    out = []
    if shutil.which('winget'):
        for r in parse(_winget('list')[1]):
            pid, shown = complete(r[1], [p['id'] for p in reg]), complete(r[0], [p['name'] for p in reg])
            p = next((p for p in reg if p['id'] == pid or p['name'] == shown), {'size': 0, 'publisher': ''})
            out.append({'name': pid, 'version': r[2], 'size': p['size'],
                        'summary': shown + (' (%s)' % p['publisher'] if p['publisher'] else '')})
    if not out:
        out = [{'name': p['name'], 'version': p['version'], 'size': p['size'], 'summary': p['publisher']} for p in sorted(reg, key=lambda p: p['name'].lower())]
    return {'manager': manager(), 'packages': out}


def upgradable():
    if not shutil.which('winget'):
        return {'manager': manager(), 'packages': []}
    return {'manager': 'winget', 'packages': [{'name': r[1], 'old': r[2], 'new': r[3]} for r in parse(_winget('upgrade')[1]) if len(r) > 3 and r[3]]}


def search(q):
    q = (q or '').strip()
    if not q or len(q) > 80 or q.startswith('-'):
        raise ApiError(400, 'Type something to search for.')
    return {'manager': 'winget', 'packages': [{'name': r[1], 'summary': '%s %s' % (r[0], r[2])} for r in parse(_winget('search', '--query', q)[1])]}


def act(action, names=()):
    exe = _need()
    names = [n for n in names if isinstance(n, str)]
    if any(not PKG.match(n) for n in names):
        raise ApiError(400, 'winget did not give the whole id of that program. Use Settings, Apps on the PC.' if any('…' in n for n in names)
                       else 'Not a valid package id.')
    agree = ['--accept-package-agreements']
    if action == 'refresh':
        cmds = [[exe, 'source', 'update', '--disable-interactivity']]
    elif action == 'upgrade':
        cmds = [[exe, 'upgrade', '--all', '--silent', *agree, *_QUIET]]
    elif action in ('install', 'remove'):
        if not names:
            raise ApiError(400, 'Choose at least one package.')
        verb = ['install'] if action == 'install' else ['uninstall']
        cmds = [[exe, *verb, '--id', n, '--exact', '--silent', *(agree if action == 'install' else []), *_QUIET] for n in names]
    else:
        raise ApiError(400, 'Unknown package action.')
    title = '%s %s' % (action.capitalize(), ' '.join(names)) if names else action.capitalize()
    return jobs.start(title, cmds, clean=_job_line)
