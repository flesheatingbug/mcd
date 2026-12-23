"""Turns hosting on for real on this Windows PC and uses it like a paired device would.

  python tests/windows_host.py "C:\\...\\MirrorCloneDesktop.exe" [--keep] [--check]

Needs an administrator prompt, and changes this PC (a scheduled task, a firewall rule), so it is meant for the
throwaway machines GitHub Actions gives us. --check only looks whether hosting still answers; --keep leaves it on.
--limited sets hosting up for a new ordinary account and uses it without administrator rights. Nobody can sign in to that
account's desktop here, so that Windows starts the task at sign-in is not covered: the host is started as the account."""
import ctypes
import json
import os
import secrets
import subprocess
import sys
import time
from ctypes import wintypes

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
from mcd_client import net  # noqa: E402
from mcd_host import control  # noqa: E402
from mcd_host.osapi import service  # noqa: E402

EXE = sys.argv[1]
failed = []


def check(name, ok, detail=''):
    print('%s %s%s' % ('ok  ' if ok else 'FAIL', name, '  ' + str(detail) if detail != '' else ''), flush=True)
    if not ok:
        failed.append(name)
    return ok


def refused(name, status, fn):
    try:
        fn()
        check(name, False, 'was not refused')
    except net.HostError as e:
        check(name, e.status == status, '%d %s' % (e.status, e.message))


def hosting(*args):
    subprocess.run([EXE, 'hosting', *args], timeout=180)


def terminal(api):
    t = api.open_terminal(100, 30, api.get('/api/info')['home'])
    out = b''
    t.write(b'echo ("mcd-" + (40+2)); whoami; (Get-Location).Path; $Host.UI.RawUI.WindowSize.Width\r')
    t.resize(120, 40)
    asked = False
    end = time.time() + 60
    code = None
    while time.time() < end:
        f = t.read()
        if not f:
            break
        if f[0] == b'x':
            code = f[1]
            break
        out += f[1]
        if b'\x1b[6n' in f[1]:
            t.write(b'\x1b[1;1R')
        if b'mcd-42' in out and not asked:
            asked = True
            t.write(b'exit 7\r')
    text = out.decode(errors='replace')
    print(repr(text[-1500:]))
    check('terminal runs commands', 'mcd-42' in text)
    check('terminal ends with the exit code', code == b'7', code)
    t2 = api.open_terminal(80, 24)
    t2.read()
    t2.close()


def main():
    st = service.status()
    if '--check' in sys.argv:
        end = time.time() + 40
        while not st['active'] and time.time() < end:
            time.sleep(1)
            st = service.status()
        check('hosting is still on', st['active'], st)
        return
    t0 = time.time()
    hosting('on')
    st = service.status()
    log = os.path.join(service.state_dir(), 'host.log')
    if not check('hosting turns on', st['active'], '%s after %.1f s' % (st, time.time() - t0)):
        for n in ('host.log', 'install-result.json'):
            p = os.path.join(service.state_dir(), n)
            print(n, open(p).read() if os.path.exists(p) else 'missing')
        return
    check('runs without anyone signed in', st['logon'] == 'S4U', st['logon'])
    code = control.call('pair')
    addr = '127.0.0.1:' + code['listen'].rsplit(':', 1)[1]
    fp, hello = net.probe(addr)
    check('certificate matches', fp == code['fingerprint'])
    print(hello)
    api = net.Host(net.Endpoint(net.pair(addr, fp, code['code'], 'CI device')))
    refused('a used code', 403, lambda: net.pair(addr, fp, code['code'], 'again'))

    i = api.get('/api/info')
    print(json.dumps(i, indent=1))
    check('info', i['os']['id'] == 'windows' and i['memory']['total'] > 0 and i['disks'] and i['account']['manager'])
    home = i['home']
    pl = api.get('/api/fs/places')['places']
    print([p['name'] + ' ' + p['path'] for p in pl])
    check('drives', any(e['path'] == '/C:' for e in api.get('/api/fs/list', path='/')['entries']))
    ls = api.get('/api/fs/list', path=home)
    check('home lists', ls['path'] == home and any(e['name'] == 'AppData' and e.get('hidden') for e in ls['entries']))
    d = home + '/mcd test ü'
    api.post('/api/fs/mkdir', {'path': d})
    data = os.urandom(3_000_000)
    api.put_bytes(d + '/a.bin', data)
    check('upload and download', api.read_bytes(d + '/a.bin') == data)
    api.post('/api/fs/copy', {'src': d + '/a.bin', 'dst': d + '/b.bin'})
    api.post('/api/fs/rename', {'src': d + '/b.bin', 'dst': d + '/B.bin'})
    names = sorted(e['name'] for e in api.get('/api/fs/list', path=d)['entries'])
    check('copy and rename', names == ['B.bin', 'a.bin'], names)
    refused('stream names', 400, lambda: api.put_bytes(d + '/a.txt:hidden', b'x'))
    refused('deleting a drive', 400, lambda: api.post('/api/fs/delete', {'path': '/C:'}))
    api.post('/api/fs/trash', {'path': d + '/B.bin'})
    native = os.path.join(os.path.expanduser('~'), 'mcd test ü')
    sh = subprocess.run(['powershell', '-NoProfile', '-Command', "(New-Object -ComObject Shell.Application).NameSpace(10).Items() | % Name"],
                        capture_output=True, text=True).stdout
    check('Recycle Bin', not os.path.exists(os.path.join(native, 'B.bin')) and 'B' in sh, sh.split())
    target = os.path.join(native, 'target')
    os.mkdir(target)
    open(os.path.join(target, 'keep.txt'), 'w').close()
    subprocess.run(['cmd', '/c', 'mklink', '/J', os.path.join(native, 'junction'), target], capture_output=True)
    api.post('/api/fs/delete', {'path': d + '/junction'})
    check('deleting a junction keeps its target', os.path.exists(os.path.join(target, 'keep.txt')) and not os.path.lexists(os.path.join(native, 'junction')))
    os.chmod(os.path.join(target, 'keep.txt'), 0o444)
    api.post('/api/fs/delete', {'path': d})
    check('delete a folder with a read-only file', not os.path.exists(native))

    terminal(api)

    api.get('/api/processes')
    burn = subprocess.Popen([sys.executable, '-c', 'while True: pass'])
    time.sleep(3)
    t0 = time.time()
    ps = api.get('/api/processes')['processes']
    print('%d processes in %.2f s; busiest: %s' % (len(ps), time.time() - t0, sorted(((p['cpu'], p['name']) for p in ps), reverse=True)[:4]))
    api.get('/api/processes')
    time.sleep(2)
    me = next((p for p in api.get('/api/processes')['processes'] if p['pid'] == burn.pid), None)
    check('processes with CPU', bool(me) and me['cpu'] > 20, me)
    api.post('/api/processes/signal', {'pid': burn.pid, 'signal': 'term'})
    check('end a process', burn.wait(10) is not None)

    sv = api.get('/api/services')['services']
    check('services', len(sv) > 50 and any(s['name'] == 'EventLog' and s['active'] == 'active' for s in sv), len(sv))
    print(api.get('/api/services/status', name='EventLog')['text'][:300])
    print(api.get('/api/services/journal', name='Spooler', lines=3)['text'][:600])
    refused('a service name with code in it', 400, lambda: api.get('/api/services/status', name="x'; calc"))

    t0 = time.time()
    pk = api.get('/api/packages/installed')
    print('packages: %s, %d in %.1f s, %s' % (pk['manager'], len(pk['packages']), time.time() - t0, pk['packages'][:6]))
    cut = [p['name'] for p in pk['packages'] if '…' in p['name']]
    print('%d ids cut short: %s' % (len(cut), cut[:3]))
    check('program ids are whole', not any(c.startswith('ARP') for c in cut), cut)
    check('installed programs', len(pk['packages']) > 5 and '\ufffd' not in json.dumps(pk, ensure_ascii=False))
    if pk['manager'] == 'winget':
        up = api.get('/api/packages/upgradable')['packages']
        print('updates:', up[:4])
        found = api.get('/api/packages/search', q='notepad++')['packages']
        check('winget search', any(p['name'] == 'Notepad++.Notepad++' for p in found), found[:3])
    if i['features']['docker']:
        try:
            print('docker:', len(api.get('/api/docker/containers')['containers']), 'containers;', [x['tags'] for x in api.get('/api/docker/images')['images']][:3])
            check('docker', True)
        except net.HostError as e:
            check('docker', False, e.message)

    rule = subprocess.run(['netsh', 'advfirewall', 'firewall', 'show', 'rule', 'name=all'], capture_output=True, text=True, errors='replace').stdout
    check('firewall rule', 'Mirror Clone Desktop hosting' in rule)
    acl = subprocess.run(['powershell', '-NoProfile', '-Command', "$s=New-Object -ComObject Schedule.Service; $s.Connect(); "
                          "$s.GetFolder('\\').GetTasks(0) | ? Name -like 'MirrorClone*' | % { $_.GetSecurityDescriptor(4) }"], capture_output=True, text=True).stdout
    check('the person may start the task without a prompt', 'S-1-5-21' in acl or ';LA)' in acl, acl.strip())

    hosting('off')
    check('hosting turns off', not service.status()['active'])
    hosting('on')
    check('and on again', service.status()['active'])
    check('still paired', api.get('/api/info')['hostname'] == i['hostname'])
    hosting('on', '--admin')
    a = api.get('/api/info')['account']
    check('administrator tasks', a['admin'], a)
    api.post('/api/services/action', {'name': 'Spooler', 'action': 'restart'})
    check('restart a service', any(s['name'] == 'Spooler' and s['active'] == 'active' for s in api.get('/api/services')['services']))
    cid = control.call('clients')['clients'][0]['id']
    control.call('revoke', id=cid)
    refused('a removed device', 401, lambda: api.get('/api/info'))
    bad = [x for x in open(log, encoding='utf-8') if 'ERROR' in x]
    check('no errors in the log', not bad, bad)
    if '--keep' not in sys.argv:
        hosting('remove')


class StartupInfo(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('names', wintypes.LPWSTR * 3), ('numbers', wintypes.DWORD * 8), ('show', wintypes.WORD * 2),
                ('reserved', wintypes.LPVOID), ('handles', wintypes.HANDLE * 3)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [('process', wintypes.HANDLE), ('thread', wintypes.HANDLE), ('pid', wintypes.DWORD), ('tid', wintypes.DWORD)]


def start_as(user, password, args, folder):
    """Start a program as another account, with that account's profile and environment."""
    adv = ctypes.WinDLL('advapi32', use_last_error=True)
    si, pi = StartupInfo(ctypes.sizeof(StartupInfo)), ProcessInfo()
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
    if not adv.CreateProcessWithLogonW(user, '.', password, 1, None, line, 0, None, folder, ctypes.byref(si), ctypes.byref(pi)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pi.pid


def others_process(api, pw, folder):
    """An administrator's process from a sign-in of its own must be safe. (One from this script's sign-in is not a fair test:
    start_as puts this sign-in's id in the host's token too, and Windows lets a sign-in end its own processes.)"""
    ps = lambda c: subprocess.run(['powershell', '-NoProfile', '-Command', c], capture_output=True, text=True, errors='replace')  # noqa: E731
    out = os.path.join(folder, 'logon.txt')
    start_as('mcdtest', pw, ['cmd.exe', '/c', 'whoami /groups > "%s"' % out], folder)
    time.sleep(3)
    print('sign-in id here:', subprocess.run(['whoami', '/logonid'], capture_output=True, text=True).stdout.strip())
    print('sign-in ids of a program started like the host:', [x[x.index('S-1-5-5-'):].split()[0]
                                                              for x in open(out, errors='replace') if 'S-1-5-5-' in x])
    r = ps("Register-ScheduledTask mcd-victim -Force -Action (New-ScheduledTaskAction -Execute ping.exe -Argument '-n 600 127.0.0.1') "
           "-Principal (New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType S4U -RunLevel Highest) | Out-Null; "
           "Start-ScheduledTask mcd-victim; Start-Sleep 3; (Get-Process ping).Id")
    pid = r.stdout.split()
    if check('an administrator process to try', len(pid) == 1, r.stdout + r.stderr):
        refused("ending someone else's process", 403, lambda: api.post('/api/processes/signal', {'pid': int(pid[0]), 'signal': 'term'}))
        check('it still runs', ps('(Get-Process ping).Id').stdout.split() == pid)
    ps('Stop-ScheduledTask mcd-victim; Unregister-ScheduledTask mcd-victim -Confirm:$false')


def limited():
    folder = os.path.join(os.environ.get('SystemDrive', 'C:') + os.sep, 'mcd-limited')
    pw = 'Aa1!' + secrets.token_hex(4)   # net user stops to ask when it is over 14 long
    subprocess.run(['net', 'user', 'mcdtest', pw, '/add'], check=True, stdout=subprocess.DEVNULL)
    sid = subprocess.run(['powershell', '-NoProfile', '-Command', '(Get-LocalUser mcdtest).SID.Value'], capture_output=True, text=True).stdout.strip()
    os.makedirs(folder)
    subprocess.run(['icacls', folder, '/grant', 'mcdtest:(OI)(CI)F'], check=True, stdout=subprocess.DEVNULL)
    print(subprocess.run(['icacls', os.path.dirname(EXE)], capture_output=True, text=True).stdout)
    hosting('_install', '--sid', sid, '--folder', folder)
    r = json.load(open(os.path.join(folder, 'install-result.json'), encoding='utf-8'))
    print(r)
    task = service.TASK % sid
    xml = subprocess.run(['schtasks', '/Query', '/TN', task, '/XML'], capture_output=True, text=True, errors='replace').stdout
    check('set up to run while the account is signed in', r.get('logon') == 'InteractiveToken' and sid in xml
          and '<LogonType>InteractiveToken' in xml and '<LogonTrigger>' in xml and 'HighestAvailable' not in xml, xml)
    check('says that it is not running yet', 'did not start' in r.get('problem', ''))
    log = os.path.join(folder, 'host.log')
    # the same command as in the task
    start_as('mcdtest', pw, [EXE, 'host', '--state-dir', folder, 'serve'], os.path.dirname(EXE))
    if not check('an ordinary account can host', service._wait(True, 40, folder)):
        print(open(log).read() if os.path.exists(log) else 'no log')
        return
    code = control.call('pair', state_dir=folder)
    fp, _ = net.probe('127.0.0.1:7420')
    api = net.Host(net.Endpoint(net.pair('127.0.0.1:7420', fp, code['code'], 'CI device')))
    i = api.get('/api/info')
    print(i['account'], i['home'], i['features'])
    check('it runs as that account, without administrator rights', i['account']['current'] == 'mcdtest' and not i['account']['admin'])
    check('its own home', i['home'].endswith('/mcdtest') and bool(api.get('/api/fs/list', path=i['home'])['entries']), i['home'])
    refused("someone else's files", 403, lambda: api.get('/api/fs/list', path='/C:/Users/' + os.environ['USERNAME']))
    refused('restarting a service', 403, lambda: api.post('/api/services/action', {'name': 'Spooler', 'action': 'restart'}))
    others_process(api, pw, folder)
    check('lists still work', len(api.get('/api/services')['services']) > 50 and len(api.get('/api/processes')['processes']) > 20)
    pk = api.get('/api/packages/installed')
    check('installed programs', len(pk['packages']) > 5, '%s %d' % (pk['manager'], len(pk['packages'])))
    terminal(api)
    control.call('shutdown', state_dir=folder)
    hosting('_remove', '--sid', sid)
    check('the task is gone', subprocess.run(['schtasks', '/Query', '/TN', task], capture_output=True).returncode != 0)


limited() if '--limited' in sys.argv else main()
if failed:
    sys.exit('failed: ' + ', '.join(failed))
