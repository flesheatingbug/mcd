"""What this PC is: Windows edition, hardware, disks, network, and which features the host offers."""
import functools
import os
import platform
import socket
import time

import psutil

from .. import PROTOCOL, __version__
from . import accounts, packages

_CV = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion'


def _reg(key, name, default=''):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


@functools.lru_cache(maxsize=1)
def os_release():
    name = _reg(_CV, 'ProductName', 'Windows')
    build = str(_reg(_CV, 'CurrentBuildNumber', '0'))
    if build.isdigit() and int(build) >= 22000 and _reg(_CV, 'InstallationType') == 'Client':
        name = name.replace('Windows 10', 'Windows 11')   # Windows 11 still calls itself 10 here
    ver = _reg(_CV, 'DisplayVersion')
    return {'ID': 'windows', 'ID_LIKE': '', 'NAME': name, 'PRETTY_NAME': ('%s %s' % (name, ver)).strip(),
            'VERSION_ID': ver, 'VERSION_CODENAME': '', 'BUILD': '%s.%s' % (build, _reg(_CV, 'UBR', 0))}


def features():
    return {'files': True, 'terminal': True, 'processes': True, 'docker': _has_docker(),
            'systemd': True,   # the Services app: every client looks for this name
            'packages': packages.manager(), 'users': False}


def _has_docker():
    try:
        return 'docker_engine' in os.listdir('\\\\.\\pipe\\')
    except OSError:
        return False


@functools.lru_cache(maxsize=1)
def _cpu_model():
    return ' '.join(str(_reg(r'HARDWARE\DESCRIPTION\System\CentralProcessor\0', 'ProcessorNameString')).split()) or platform.processor()


def cpu():
    return {'model': _cpu_model(), 'cores': os.cpu_count(), 'load': list(psutil.getloadavg())}


def memory():
    m, s = psutil.virtual_memory(), psutil.swap_memory()
    return {'total': m.total, 'available': m.available, 'swap_total': s.total, 'swap_free': s.free}


def disks():
    out = []
    for p in psutil.disk_partitions(all=False):
        if 'cdrom' in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        out.append({'device': p.device.rstrip('\\'), 'mount': p.mountpoint.rstrip('\\'), 'fs': p.fstype, 'total': u.total, 'free': u.free})
    return out


def network():
    stats, out = psutil.net_if_stats(), []
    for name, addrs in psutil.net_if_addrs().items():
        ips = [a for a in addrs if a.family in (socket.AF_INET, socket.AF_INET6)]
        if any(a.address in ('127.0.0.1', '::1') for a in ips):
            continue
        mac = next((a.address for a in addrs if a.family == psutil.AF_LINK), '')
        out.append({'name': name, 'state': 'UP' if name in stats and stats[name].isup else 'DOWN', 'mac': mac,
                    'addrs': [a.address + ('/%d' % sum(bin(int(x)).count('1') for x in a.netmask.split('.')) if a.netmask and '.' in a.netmask else '')
                              for a in ips]})
    return out


def info():
    rel = os_release()
    return {
        'agent': {'version': __version__, 'protocol': PROTOCOL, 'user': accounts.self_name()},
        'hostname': socket.gethostname(),
        'os': {'id': 'windows', 'id_like': '', 'name': rel['NAME'], 'pretty': rel['PRETTY_NAME'], 'version': rel['VERSION_ID'],
               'codename': '', 'kernel': 'Windows NT %s' % rel['BUILD'], 'arch': platform.machine()},
        'desktop': 'windows',
        'features': features(),
        'cpu': cpu(),
        'memory': memory(),
        'disks': disks(),
        'network': network(),
        'uptime': time.time() - psutil.boot_time(),
        'time': time.time(),
        'home': accounts.home(),
    }
