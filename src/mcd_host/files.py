"""File manager operations. The permissions of the account the agent runs as decide what is allowed.

Paths in and out are '/' paths; on Windows win/paths.py translates them (C:\\Users is /C:/Users)."""
import datetime
import mimetypes
import os
import shutil
import stat
import urllib.parse

from .util import WINDOWS, ApiError

if WINDOWS:
    from .win import paths as winpaths, shell as winshell
else:
    import grp
    import pwd


def clean(path):
    if not path or not isinstance(path, str):
        raise ApiError(400, 'A path is required.')
    if WINDOWS:
        return winpaths.to_native(path)
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        raise ApiError(400, 'Paths must be absolute.')
    return os.path.normpath(path)


def _api(path):
    return winpaths.to_api(path) if WINDOWS else path


def _is_top(path):
    """The root folder, or on Windows also a whole drive or share: never moved or deleted."""
    return path == '/' or (WINDOWS and winpaths.is_top(path))


def _owner(uid, gid):
    if WINDOWS:
        return '', ''
    try:
        u = pwd.getpwuid(uid).pw_name
    except KeyError:
        u = str(uid)
    try:
        g = grp.getgrgid(gid).gr_name
    except KeyError:
        g = str(gid)
    return u, g


def entry(path, name=None):
    if WINDOWS and path == '/':
        return {'name': 'This PC', 'path': '/', 'type': 'dir', 'size': 0, 'mtime': 0, 'mode': '', 'owner': '', 'group': '',
                'target': None, 'mime': None}
    st = os.lstat(path)
    kind = 'dir' if stat.S_ISDIR(st.st_mode) else 'link' if stat.S_ISLNK(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode) else 'other'
    target = None
    if kind == 'link':
        target = _api(os.readlink(path))
        try:
            if os.path.isdir(path):
                kind = 'dirlink'
        except OSError:
            pass
    u, g = _owner(st.st_uid, st.st_gid)
    name = name or os.path.basename(path) or _api(path).strip('/') or '/'
    e = {'name': name, 'path': _api(path), 'type': kind, 'size': st.st_size, 'mtime': st.st_mtime,
            'mode': stat.filemode(st.st_mode), 'owner': u, 'group': g, 'target': target,
            'mime': mimetypes.guess_type(name)[0] if kind == 'file' else None}
    if WINDOWS and st.st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN:
        e['hidden'] = True   # Linux hides names that start with a dot; Windows marks the file
    return e


def _oserr(e):
    if getattr(e, 'winerror', None) in (32, 33):
        return ApiError(409, 'A program on the PC has it open: %s' % (e.filename or ''))
    if isinstance(e, PermissionError):
        return ApiError(403, 'Permission denied: %s' % (e.filename or ''))
    if isinstance(e, FileNotFoundError):
        return ApiError(404, 'Not found: %s' % (e.filename or ''))
    if isinstance(e, FileExistsError):
        return ApiError(409, 'Already exists: %s' % (e.filename or ''))
    return ApiError(400, str(e))


def _drives():
    out = []
    for d, label, _type in winshell.drives():
        try:
            changed = os.stat(d + '\\').st_mtime
        except OSError:
            changed = 0   # a network drive that is not connected right now
        out.append({'name': '%s (%s)' % (label, d) if label else d, 'path': '/' + d, 'type': 'dir', 'size': 0, 'mtime': changed, 'mode': '',
                    'owner': '', 'group': '', 'target': None, 'mime': None})
    return {'path': '/', 'parent': None, 'entries': out, 'writable': False}


def listdir(path):
    path = clean(path)
    if WINDOWS and path == '/':
        return _drives()
    try:
        names = os.listdir(path)
    except OSError as e:
        raise _oserr(e)
    out = []
    for n in names:
        try:
            out.append(entry(os.path.join(path, n), n))
        except OSError:
            continue
    parent = winpaths.parent(_api(path)) if WINDOWS else os.path.dirname(path) if path != '/' else None
    return {'path': _api(path), 'parent': parent, 'entries': out,
            'writable': os.access(path, os.W_OK)}


def stat_path(path):
    path = clean(path)
    try:
        return entry(path)
    except OSError as e:
        raise _oserr(e)


def open_read(path):
    path = clean(path)
    try:
        if os.path.isdir(path):
            raise ApiError(400, 'That is a folder.')
        f = open(path, 'rb')
        return f, os.fstat(f.fileno()).st_size
    except OSError as e:
        raise _oserr(e)


def write_stream(path, rfile, length, on_open=None):
    path = clean(path)
    tmp = path + '.mcd-part'
    try:
        with open(tmp, 'wb') as f:
            if on_open:
                on_open()
            left = length
            while left > 0:
                chunk = rfile.read(min(1 << 20, left))
                if not chunk:
                    raise ApiError(400, 'Upload was cut off.')
                f.write(chunk)
                left -= len(chunk)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise _oserr(e)
    return entry(path)


def mkdir(path):
    path = clean(path)
    try:
        os.mkdir(path)
    except OSError as e:
        raise _oserr(e)
    return entry(path)


def rename(src, dst):
    src, dst = clean(src), clean(dst)
    if _is_top(src):
        raise ApiError(400, 'Refusing to move %s.' % _api(src))
    if os.path.exists(dst) and not (WINDOWS and os.path.normcase(src) == os.path.normcase(dst)):   # tomas -> Tomas is fine
        raise ApiError(409, 'Something called %s already exists.' % os.path.basename(dst))
    try:
        (shutil.move if WINDOWS else os.rename)(src, dst)   # a move to another drive is a copy on Windows
    except shutil.Error as e:
        raise ApiError(400, str(e))
    except OSError as e:
        raise _oserr(e)
    return entry(dst)


def copy(src, dst):
    src, dst = clean(src), clean(dst)
    if os.path.exists(dst):
        raise ApiError(409, 'Something called %s already exists.' % os.path.basename(dst))
    try:
        if os.path.isdir(src) and not os.path.islink(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst, follow_symlinks=False)
    except OSError as e:
        raise _oserr(e)
    return entry(dst)


def _trash_dir():
    base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    t = os.path.join(base, 'Trash')
    os.makedirs(os.path.join(t, 'files'), exist_ok=True)
    os.makedirs(os.path.join(t, 'info'), exist_ok=True)
    return t


def trash(path):
    """Move to the freedesktop trash of the agent user (same as a desktop's file manager would)."""
    path = clean(path)
    if _is_top(path):
        raise ApiError(400, 'Refusing to trash %s.' % _api(path))
    if WINDOWS:
        try:
            return winshell.recycle(path)
        except OSError as e:
            raise _oserr(e)
    t = _trash_dir()
    base = os.path.basename(path)
    name, i = base, 1
    while os.path.lexists(os.path.join(t, 'files', name)):
        i += 1
        name = '%s.%d' % (base, i)
    try:
        with open(os.path.join(t, 'info', name + '.trashinfo'), 'w') as f:
            f.write('[Trash Info]\nPath=%s\nDeletionDate=%s\n' % (
                urllib.parse.quote(path), datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')))
        shutil.move(path, os.path.join(t, 'files', name))
    except OSError as e:
        try:
            os.unlink(os.path.join(t, 'info', name + '.trashinfo'))
        except OSError:
            pass
        raise _oserr(e)
    return {'trashed': path, 'as': name}


def _is_junction(path):
    return os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def _writable(path):
    """Windows refuses to delete a file marked read-only; its file manager clears the mark after asking."""
    if WINDOWS and not os.path.islink(path):
        os.chmod(path, stat.S_IWRITE)


def _retry_writable(func, path, exc):
    _writable(path)
    func(path)


def delete(path):
    path = clean(path)
    if _is_top(path):
        raise ApiError(400, 'Refusing to delete %s.' % _api(path))
    try:
        if WINDOWS and os.path.isdir(path) and _is_junction(path):
            os.rmdir(path)   # removes the junction, not what it points to
        elif os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, **({'onerror': _retry_writable} if WINDOWS else {}))
        else:
            _writable(path)
            os.unlink(path)
    except OSError as e:
        raise _oserr(e)
    return {'deleted': _api(path)}


def places():
    if WINDOWS:
        return winshell.places()
    home = os.path.expanduser('~')
    out = [{'name': 'Home', 'path': home, 'icon': 'home'}]
    for n, icon in (('Desktop', 'desktop'), ('Documents', 'documents'), ('Downloads', 'downloads'),
                    ('Music', 'music'), ('Pictures', 'pictures'), ('Videos', 'videos')):
        p = os.path.join(home, n)
        if os.path.isdir(p):
            out.append({'name': n, 'path': p, 'icon': icon})
    t = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.join(home, '.local/share'), 'Trash/files')
    out.append({'name': 'Trash', 'path': t, 'icon': 'trash'})
    out.append({'name': 'Computer', 'path': '/', 'icon': 'computer'})
    for p in ('/etc', '/var/log', '/srv', '/opt', '/mnt', '/media'):
        if os.path.isdir(p):
            out.append({'name': p, 'path': p, 'icon': 'folder'})
    return out
