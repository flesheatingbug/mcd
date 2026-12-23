"""What this machine is: OS, hardware, disks, network, and which features the agent offers."""
import json
import os
import platform
import socket
import time

from . import PROTOCOL, __version__
from .util import have, read, run

REAL_FS = {'ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'zfs', 'vfat', 'exfat', 'ntfs', 'ntfs3', 'f2fs', 'fuseblk', 'nfs', 'nfs4', 'cifs', 'bcachefs'}


def os_release():
    out = {}
    for line in read('/etc/os-release').splitlines():
        k, _, v = line.partition('=')
        if k:
            out[k] = v.strip().strip('"')
    return out


def desktop_session():
    """None on a headless server; the desktop name when a graphical session is running."""
    for name in ('plasmashell', 'gnome-shell', 'xfce4-session', 'cinnamon', 'mate-session'):
        for pid in os.listdir('/proc'):
            if pid.isdigit() and read('/proc/%s/comm' % pid).strip() == name:
                return {'plasmashell': 'kde', 'gnome-shell': 'gnome', 'xfce4-session': 'xfce',
                        'cinnamon': 'cinnamon', 'mate-session': 'mate'}[name]
    return None


def features():
    f = {
        'files': True,
        'terminal': True,
        'processes': True,
        'docker': os.path.exists('/var/run/docker.sock'),
        'systemd': os.path.isdir('/run/systemd/system'),
        'packages': 'apt' if have('dpkg-query') and have('apt-get') else ('pacman' if have('pacman') else None),
        'users': True,
    }
    return f


def cpu():
    model = ''
    for line in read('/proc/cpuinfo').splitlines():
        if line.startswith('model name'):
            model = line.split(':', 1)[1].strip()
            break
    return {'model': model or platform.processor(), 'cores': os.cpu_count(), 'load': list(os.getloadavg())}


def memory():
    m = {}
    for line in read('/proc/meminfo').splitlines():
        k, _, v = line.partition(':')
        parts = v.split()
        if parts:
            m[k] = int(parts[0]) * 1024
    return {'total': m.get('MemTotal', 0), 'available': m.get('MemAvailable', 0),
            'swap_total': m.get('SwapTotal', 0), 'swap_free': m.get('SwapFree', 0)}


def disks():
    out, seen = [], set()
    for line in read('/proc/mounts').splitlines():
        dev, mnt, fs = line.split()[:3]
        if fs not in REAL_FS or dev in seen:
            continue
        mnt = mnt.replace('\\040', ' ')
        try:
            st = os.statvfs(mnt)
        except OSError:
            continue
        seen.add(dev)
        out.append({'device': dev, 'mount': mnt, 'fs': fs, 'total': st.f_blocks * st.f_frsize,
                    'free': st.f_bavail * st.f_frsize})
    return out


def network():
    code, out, _ = run(['ip', '-j', 'addr'], timeout=5)
    res = []
    if code == 0:
        try:
            for i in json.loads(out):
                if i.get('ifname') == 'lo':
                    continue
                res.append({'name': i.get('ifname'), 'state': i.get('operstate'), 'mac': i.get('address'),
                            'addrs': ['%s/%s' % (a['local'], a['prefixlen']) for a in i.get('addr_info', [])]})
        except (ValueError, KeyError):
            pass
    return res


def uptime():
    try:
        return float(read('/proc/uptime').split()[0])
    except (IndexError, ValueError):
        return 0.0


def info():
    rel = os_release()
    return {
        'agent': {'version': __version__, 'protocol': PROTOCOL, 'user': _user()},
        'hostname': socket.gethostname(),
        'os': {'id': rel.get('ID', 'linux'), 'id_like': rel.get('ID_LIKE', ''), 'name': rel.get('NAME', 'Linux'),
               'pretty': rel.get('PRETTY_NAME', 'Linux'), 'version': rel.get('VERSION_ID', ''),
               'codename': rel.get('VERSION_CODENAME', ''), 'kernel': platform.release(), 'arch': platform.machine()},
        'desktop': desktop_session(),
        'features': features(),
        'cpu': cpu(),
        'memory': memory(),
        'disks': disks(),
        'network': network(),
        'uptime': uptime(),
        'time': time.time(),
        'home': os.path.expanduser('~'),
    }


def _user():
    import pwd
    return pwd.getpwuid(os.geteuid()).pw_name
