r"""Windows paths as the host API shows them.

The API speaks '/' paths, so every client (also older ones, and the phone) can open a Windows host:
  C:\Users\Tomas   <->  /C:/Users/Tomas
  \\nas\share\x    <->  //nas/share/x
and '/' is "This PC", the list of drives. Native paths are accepted too, since people type them."""
import ntpath
import re

from ..util import ApiError

ROOT = '/'
_DRIVE = re.compile(r'^/*([A-Za-z]):(?:[\\/]+(.*))?$', re.S)
_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')   # ':' would open an alternate data stream, '?' a device path


def _parts(rest):
    out = []
    for p in re.split(r'[\\/]+', rest or ''):
        if p in ('', '.'):
            continue
        if p == '..':
            if out:
                out.pop()
            continue
        if _BAD.search(p):
            raise ApiError(400, 'Windows does not allow %s in a name: %s' % (' '.join('<>:"|?*'), p))
        out.append(p)
    return out


def to_native(path):
    """API or Windows path -> Windows path. '/' stays '/' (the list of drives)."""
    if not path or not isinstance(path, str):
        raise ApiError(400, 'A path is required.')
    if path.strip('/\\') == '':
        return ROOT
    if path == '~' or path[:2] in ('~/', '~\\'):
        path = ntpath.expanduser('~') + path[1:]
    m = _DRIVE.match(path)
    if m:
        return m.group(1).upper() + ':\\' + '\\'.join(_parts(m.group(2)))
    if re.match(r'^[\\/]{2}[^\\/]', path):
        p = _parts(path)
        if len(p) < 2 or p[0] == '.':
            raise ApiError(400, 'A network path needs a server and a share, like //server/share.')
        return '\\\\' + '\\'.join(p)
    if path[0] in '/\\':
        raise ApiError(400, 'Start with a drive, like C:\\ or /C:/.')
    raise ApiError(400, 'Paths must be absolute.')


def to_api(native):
    """Windows path -> API path."""
    if native == ROOT:
        return ROOT
    if native[:4] == '\\\\?\\':
        native = '\\\\' + native[8:] if native[4:8].upper() == 'UNC\\' else native[4:]
    p = native.replace('\\', '/')
    if p.startswith('//'):
        return p.rstrip('/')
    return '/' + p.rstrip('/') if re.match(r'^[A-Za-z]:', p) else p


def is_top(native):
    """'This PC', a whole drive or a whole network share: never deleted or moved."""
    return native == ROOT or not ntpath.splitdrive(native)[1].strip('\\/')


def parent(api_path):
    if api_path == ROOT:
        return None
    if api_path.startswith('//') and api_path.count('/') <= 3:
        return ROOT
    return api_path.rsplit('/', 1)[0] or ROOT
