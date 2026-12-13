"""File manager operations. The agent's own Unix permissions decide what is allowed."""
import datetime
import grp
import mimetypes
import os
import pwd
import shutil
import stat
import urllib.parse

from .util import ApiError


def clean(path):
    if not path or not isinstance(path, str):
        raise ApiError(400, 'A path is required.')
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        raise ApiError(400, 'Paths must be absolute.')
    return os.path.normpath(path)


def _owner(uid, gid):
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
    st = os.lstat(path)
    kind = 'dir' if stat.S_ISDIR(st.st_mode) else 'link' if stat.S_ISLNK(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode) else 'other'
    target = None
    if kind == 'link':
        target = os.readlink(path)
        try:
            if os.path.isdir(path):
                kind = 'dirlink'
        except OSError:
            pass
    u, g = _owner(st.st_uid, st.st_gid)
    name = name or os.path.basename(path) or '/'
    return {'name': name, 'path': path, 'type': kind, 'size': st.st_size, 'mtime': st.st_mtime,
            'mode': stat.filemode(st.st_mode), 'owner': u, 'group': g, 'target': target,
            'mime': mimetypes.guess_type(name)[0] if kind == 'file' else None}


def _oserr(e):
    if isinstance(e, PermissionError):
        return ApiError(403, 'Permission denied: %s' % (e.filename or ''))
    if isinstance(e, FileNotFoundError):
        return ApiError(404, 'Not found: %s' % (e.filename or ''))
    if isinstance(e, FileExistsError):
        return ApiError(409, 'Already exists: %s' % (e.filename or ''))
    return ApiError(400, str(e))


def listdir(path):
    path = clean(path)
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
    return {'path': path, 'parent': os.path.dirname(path) if path != '/' else None, 'entries': out,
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
    if os.path.exists(dst):
        raise ApiError(409, 'Something called %s already exists.' % os.path.basename(dst))
    try:
        os.rename(src, dst)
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
    if path == '/':
        raise ApiError(400, 'Refusing to trash /.')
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


def delete(path):
    path = clean(path)
    if path == '/':
        raise ApiError(400, 'Refusing to delete /.')
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    except OSError as e:
        raise _oserr(e)
    return {'deleted': path}


def places():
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
