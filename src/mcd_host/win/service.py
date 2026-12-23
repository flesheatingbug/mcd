"""Turn hosting this PC on or off.

Hosting is a scheduled task that starts with the PC and runs the host as the person who turned it on, also before
they sign in. Making the task and the firewall rule needs one Windows administrator prompt; after that, on and off
only start and stop the task. Files, all in state_dir():
  mcd-host.db, cert.pem, key.pem   paired devices and the certificate
  control.json                     how the app reaches the running host (see control.py)
  service.json                     how the task was made
  off                              present when hosting is switched off: the task then ends right away
"""
import ctypes
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from xml.sax.saxutils import escape

from ..util import ApiError, run

TASK = 'MirrorCloneDesktopHost-%s'
RULE = 'Mirror Clone Desktop hosting (%s)'
PORT = 7420
# home and office networks, and the range Tailscale uses; never the open internet
NETWORKS = 'LocalSubnet,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fe80::/64,fc00::/7'


def state_dir():
    return os.environ.get('MCD_STATE_DIR') or os.path.join(
        os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local'), 'Mirror Clone Desktop', 'host')


def _p(name, folder=None):
    return os.path.join(folder or state_dir(), name)


def _conf():
    try:
        with open(_p('service.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _command():
    """Program, arguments before ours, and folder to start it in."""
    if getattr(sys, 'frozen', False):
        return sys.executable, [], os.path.dirname(sys.executable)
    pyw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return pyw if os.path.exists(pyw) else sys.executable, ['-m', 'mcd'], src


def _call(op, **kw):
    from .. import control
    return control.call(op, **kw)


def _running(folder=None, timeout=3):
    try:
        return _call('status', timeout=timeout, state_dir=folder)
    except (ApiError, OSError, ValueError):
        return None


def _wait(want, seconds, folder=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if bool(_running(folder, 2)) == want:
            return True
        time.sleep(0.5)
    return False


def status():
    c = _conf()
    active = bool(_running())
    return {'installed': True, 'active': active, 'enabled': bool(c) and not os.path.exists(_p('off')),
            'state': 'active' if active else 'inactive', 'admin': bool(c.get('admin')), 'logon': c.get('logon', ''),
            'needs_prompt': not c}


def set_hosting(on, admin=None):
    """Returns (ok, message). admin: let devices do administrator tasks (None = as it was)."""
    try:
        if not on:
            os.makedirs(state_dir(), exist_ok=True)
            with open(_p('off'), 'w'):
                pass
            pause()
            return True, 'Hosting is off.'
        c = _conf()
        want = bool(c.get('admin')) if admin is None else bool(admin)
        try:
            os.unlink(_p('off'))
        except OSError:
            pass
        exe, _, _ = _command()
        if c and c.get('exe') == exe and bool(c.get('admin')) == want:
            if _running() or (_start(c['task']) and _wait(True, 20)):
                return True, 'Hosting is on.'
        pause()
        _elevated_install(want)
        return True, 'Hosting is on.'
    except ApiError as e:
        return False, e.message
    except OSError as e:
        return False, str(e)


def pause():
    """Stop the running host until the task starts again; returns once its files are free."""
    try:
        pid = _call('shutdown', timeout=5).get('pid')
    except (ApiError, OSError, ValueError):
        return
    import psutil
    try:
        psutil.Process(pid).wait(15)
    except (psutil.Error, OSError):
        pass


def resume():
    c = _conf()
    if c and not os.path.exists(_p('off')) and not _running():
        _start(c['task'])


def remove():
    """Used by the uninstaller."""
    pause()
    if _conf():
        try:
            _elevate(['_remove', '--sid', _sid()] + (['--ungrant'] if _conf().get('granted') else []))
        except (ApiError, OSError):
            pass
        try:
            os.unlink(_p('service.json'))
        except OSError:
            pass


def _start(task):
    return run(['schtasks.exe', '/Run', '/TN', task])[0] == 0


# ---------------------------------------------------------------- the part that needs administrator rights
def _sid():
    adv, k = ctypes.WinDLL('advapi32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.LocalFree.argtypes = [wintypes.LPVOID]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    adv.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    token, n = wintypes.HANDLE(), wintypes.DWORD()
    if not adv.OpenProcessToken(k.GetCurrentProcess(), 8, ctypes.byref(token)):   # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buf = ctypes.create_string_buffer(256)
        if not adv.GetTokenInformation(token, 1, buf, 256, ctypes.byref(n)):   # TokenUser: starts with a pointer to the SID
            raise ctypes.WinError(ctypes.get_last_error())
        out = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.byref(out)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = out.value
        k.LocalFree(out)
        return sid
    finally:
        k.CloseHandle(token)


class _LsaString(ctypes.Structure):
    _fields_ = [('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', wintypes.LPWSTR)]


class _LsaAttributes(ctypes.Structure):
    _fields_ = [('Length', wintypes.ULONG), ('RootDirectory', wintypes.HANDLE), ('ObjectName', wintypes.LPVOID),
                ('Attributes', wintypes.ULONG), ('SecurityDescriptor', wintypes.LPVOID), ('SecurityQualityOfService', wintypes.LPVOID)]


def _batch_right(sid, on):
    """Give or take the right to run tasks while signed out ("Log on as a batch job"). Administrators have it; for
    other accounts Windows' own Task Scheduler window grants it when such a task is made. Returns whether it worked."""
    adv, k = ctypes.WinDLL('advapi32', use_last_error=True), ctypes.WinDLL('kernel32')
    k.LocalFree.argtypes = [wintypes.LPVOID]
    adv.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    adv.LsaOpenPolicy.argtypes = [wintypes.LPVOID, ctypes.POINTER(_LsaAttributes), wintypes.ULONG, ctypes.POINTER(wintypes.HANDLE)]
    adv.LsaAddAccountRights.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(_LsaString), wintypes.ULONG]
    adv.LsaRemoveAccountRights.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.BOOLEAN, ctypes.POINTER(_LsaString), wintypes.ULONG]
    adv.LsaClose.argtypes = [wintypes.HANDLE]
    psid, policy = ctypes.c_void_p(), wintypes.HANDLE()
    if not adv.ConvertStringSidToSidW(sid, ctypes.byref(psid)):
        return False
    try:
        attrs = _LsaAttributes(ctypes.sizeof(_LsaAttributes))
        if adv.LsaOpenPolicy(None, ctypes.byref(attrs), 0x10 | 0x800, ctypes.byref(policy)):   # create account, look up names
            return False
        name = 'SeBatchLogonRight'
        right = _LsaString(len(name) * 2, len(name) * 2 + 2, name)
        try:
            if on:
                return adv.LsaAddAccountRights(policy, psid, ctypes.byref(right), 1) == 0
            return adv.LsaRemoveAccountRights(policy, psid, False, ctypes.byref(right), 1) == 0
        finally:
            adv.LsaClose(policy)
    finally:
        k.LocalFree(psid)


class _ExecInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND), ('lpVerb', wintypes.LPCWSTR),
                ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR), ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int),
                ('hInstApp', wintypes.HINSTANCE), ('lpIDList', wintypes.LPVOID), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIcon', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]


def _elevate(args):
    """Runs `mcd hosting <args>` as administrator (Windows asks the person) and waits for it."""
    if ctypes.windll.shell32.IsUserAnAdmin():
        return cli(args)
    exe, before, folder = _command()
    shell32, k = ctypes.WinDLL('shell32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    i = _ExecInfo(ctypes.sizeof(_ExecInfo), 0x40 | 0x400, None, 'runas', exe, subprocess.list2cmdline([*before, 'hosting', *args]), folder, 0)
    if not shell32.ShellExecuteExW(ctypes.byref(i)):
        if ctypes.get_last_error() == 1223:
            raise ApiError(403, 'Windows needs an administrator to say yes once. Nothing was changed.')
        raise ctypes.WinError(ctypes.get_last_error())
    k.WaitForSingleObject(i.hProcess, 120000)
    k.CloseHandle(i.hProcess)


def _elevated_install(admin):
    folder, sid = state_dir(), _sid()
    os.makedirs(folder, exist_ok=True)
    result = _p('install-result.json')
    try:
        os.unlink(result)
    except OSError:
        pass
    _elevate(['_install', '--sid', sid, '--folder', folder] + (['--admin'] if admin else []))
    try:
        with open(result, encoding='utf-8') as f:
            r = json.load(f)
        os.unlink(result)
    except (OSError, ValueError):
        raise ApiError(500, 'Setting up hosting did not finish. Try again.')
    if r.get('error'):
        raise ApiError(500, r['error'])
    granted = r['granted'] or bool(_conf().get('granted'))
    with open(_p('service.json'), 'w', encoding='utf-8') as f:
        json.dump({'task': TASK % sid, 'exe': _command()[0], 'admin': bool(admin), 'logon': r['logon'], 'granted': granted}, f)


def task_xml(sid, exe, args, folder, admin, logon):
    """logon 'S4U' runs without anyone signed in and without storing a password; 'InteractiveToken' only while signed in."""
    trigger = '<BootTrigger/>' if logon == 'S4U' else '<LogonTrigger><UserId>%s</UserId></LogonTrigger>' % sid
    return '''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Lets your paired devices open this PC with Mirror Clone Desktop. Turn it off in the app: Settings, Hosting.</Description>
    <SecurityDescriptor>D:(A;;FA;;;BA)(A;;FA;;;SY)(A;;GRGX;;;%(sid)s)</SecurityDescriptor>
  </RegistrationInfo>
  <Triggers>%(trigger)s</Triggers>
  <Principals><Principal id="Author">
    <UserId>%(sid)s</UserId><LogonType>%(logon)s</LogonType><RunLevel>%(level)s</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>30</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>%(exe)s</Command><Arguments>%(args)s</Arguments><WorkingDirectory>%(folder)s</WorkingDirectory>
  </Exec></Actions>
</Task>''' % {'sid': escape(sid), 'trigger': trigger, 'logon': logon, 'level': 'HighestAvailable' if admin else 'LeastPrivilege',
              'exe': escape(exe), 'args': escape(args), 'folder': escape(folder)}


def _install(sid, folder, admin):
    exe, before, start_in = _command()
    task = TASK % sid
    args = subprocess.list2cmdline([*before, 'host', '--state-dir', folder, 'serve'])
    rule = 'name=' + RULE % sid
    netsh = ['netsh.exe', 'advfirewall', 'firewall']
    run([*netsh, 'delete', 'rule', rule])
    code, out, err = run([*netsh, 'add', 'rule', rule, 'dir=in', 'action=allow', 'protocol=TCP', 'localport=%d' % PORT,
                          'program=' + exe, 'profile=any', 'remoteip=' + NETWORKS])
    if code:
        raise ApiError(500, 'Windows Firewall did not accept the rule: ' + (out + err).strip())
    problems, granted = [], False
    # an ordinary account first needs the right to run while signed out; some work accounts cannot do it at all
    for logon in ('S4U', 'grant', 'InteractiveToken'):
        if logon == 'grant':
            granted, logon = _batch_right(sid, True), 'S4U'
            if not granted:
                problems.append('Windows did not give the account the right to run while signed out.')
                continue
        elif logon == 'InteractiveToken' and granted:
            _batch_right(sid, False)   # it did not help
            granted = False
        fd, xml = tempfile.mkstemp(suffix='.xml')
        with os.fdopen(fd, 'w', encoding='utf-16') as f:
            f.write(task_xml(sid, exe, args, start_in, admin, logon))
        try:
            run(['schtasks.exe', '/End', '/TN', task])
            code, out, err = run(['schtasks.exe', '/Create', '/TN', task, '/XML', xml, '/F'])
        finally:
            os.unlink(xml)
        if code:
            problems.append('%s: %s' % (logon, (err or out).strip()))
            continue
        code, out, err = run(['schtasks.exe', '/Run', '/TN', task])
        if _wait(True, 20, folder):
            return {'logon': logon, 'granted': granted}
        last = run(['powershell.exe', '-NoProfile', '-Command',
                    "'0x{0:X}' -f (Get-ScheduledTaskInfo -TaskName '%s').LastTaskResult" % task])[1].strip()
        problems.append('%s: the task did not start the host (%s, result %s).' % (logon, (err or out).strip(), last))
    raise ApiError(500, 'Could not set up hosting. %s See %s.' % (' '.join(problems), os.path.join(folder, 'host.log')))


def cli(argv):
    import argparse
    ap = argparse.ArgumentParser(prog='mcd hosting')
    ap.add_argument('cmd', choices=['on', 'off', 'status', 'pause', 'resume', 'remove', '_install', '_remove'])
    ap.add_argument('--admin', action='store_true', default=None, help='let devices do administrator tasks')
    ap.add_argument('--sid')
    ap.add_argument('--folder')
    ap.add_argument('--ungrant', action='store_true')
    a = ap.parse_args(argv or ['status'])
    if a.cmd in ('on', 'off'):
        ok, msg = set_hosting(a.cmd == 'on', a.admin)
        print(msg)
        return 0 if ok else 1
    if a.cmd == 'status':
        st = status()
        print('Hosting is %s.' % ('on' if st['active'] else 'off'))
    elif a.cmd == '_install':
        try:
            r = _install(a.sid, a.folder, bool(a.admin))
        except Exception as e:  # noqa: BLE001 - the app that is waiting shows it
            r = {'error': getattr(e, 'message', None) or str(e)}
        with open(_p('install-result.json', a.folder), 'w', encoding='utf-8') as f:
            json.dump(r, f)
    elif a.cmd == '_remove':
        run(['schtasks.exe', '/End', '/TN', TASK % a.sid])
        run(['schtasks.exe', '/Delete', '/TN', TASK % a.sid, '/F'])
        run(['netsh.exe', 'advfirewall', 'firewall', 'delete', 'rule', 'name=' + RULE % a.sid])
        if a.ungrant:
            _batch_right(a.sid, False)
    else:
        {'pause': pause, 'resume': resume, 'remove': remove}[a.cmd]()
    return 0


def prepare_serve(folder):
    """Called when the task starts the host. False when hosting is switched off."""
    if os.path.exists(_p('off', folder)):
        return False
    os.makedirs(folder, exist_ok=True)
    os.environ['MCD_STATE_DIR'] = folder
    log = logging.handlers.RotatingFileHandler(_p('host.log', folder), maxBytes=1 << 20, backupCount=1, encoding='utf-8', delay=True)
    log.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logging.getLogger().addHandler(log)
    # the packaged app points Windows at its own DLLs; programs started from here must not get those
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    return True
