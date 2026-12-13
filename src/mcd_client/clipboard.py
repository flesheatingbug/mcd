"""Copy and paste between hosts and this computer, through the system clipboard.

Copying files in a host's Files app puts three things on the clipboard:
  * application/x-mcd-files: which host, account and paths (so pasting on the same host copies
    there, without downloading anything),
  * the paths as text (paste them into a terminal or an editor),
  * once they are fetched into ~/.cache/mcd/clipboard, the local files as file URLs, so Dolphin,
    Nautilus or another host's Files app can paste them.
Pasting local files (copied in Dolphin, say) into a host's Files app uploads them, folders too."""
import json
import os
import posixpath
import shutil
import tempfile
import time

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QGuiApplication

from . import tasks
from . import osdeps
from .config import CACHE_DIR

MIME = 'application/x-mcd-files'
CACHE = os.path.join(CACHE_DIR, 'clipboard')
LIMIT = 2 << 30  # fetch at most 2 GB for other apps


def _clip():
    return QGuiApplication.clipboard()


def _payload(md):
    if md is None or not md.hasFormat(MIME):
        return None
    try:
        return json.loads(bytes(md.data(MIME)).decode())
    except ValueError:
        return None


def _mime(payload, local=None):
    md = QMimeData()
    md.setData(MIME, json.dumps(payload).encode())
    md.setText('\n'.join(payload['paths']))
    if local:
        urls = [QUrl.fromLocalFile(p) for p in local]
        md.setUrls(urls)
        mode = 'cut' if payload['mode'] == 'cut' and False else 'copy'  # other apps always copy from the cache
        md.setData('x-special/gnome-copied-files', ('%s\n' % mode + '\n'.join(u.toString() for u in urls)).encode())
    return md


def copy_host_files(session, mode, entries, notify):
    """Put host files on the clipboard; fetch them in the background for other apps."""
    payload = {'host': session.hc['id'], 'host_name': session.hc['name'], 'account': session.account(),
               'mode': mode, 'paths': [e['path'] for e in entries], 'stamp': time.time(), 'ready': False}
    _clip().setMimeData(_mime(payload))
    notify('%d item(s) ready to %s. Fetching a copy for other apps…' % (len(entries), 'move' if mode == 'cut' else 'copy'))

    def work():
        _prune()
        dest = tempfile.mkdtemp(prefix='%d-' % int(time.time()), dir=_ensure(CACHE))
        budget = [LIMIT]
        out = []
        for e in entries:
            local = os.path.join(dest, osdeps.safe_filename(e['name']))
            _fetch(session.api, e['path'], e['type'] in ('dir', 'dirlink'), local, budget)
            out.append(local)
        return out

    def done(local, err):
        cur = _payload(_clip().mimeData())
        if not cur or cur.get('stamp') != payload['stamp']:
            return  # something else was copied meanwhile
        if err:
            return notify('Ready to paste on %s. Not available to other apps: %s' % (session.hc['name'], getattr(err, 'message', err)))
        _clip().setMimeData(_mime(dict(payload, ready=True), local))
        notify('Copied. Paste on any host, or in your own file manager.')
    tasks.run(work, done)


def _ensure(d):
    os.makedirs(d, exist_ok=True)
    return d


def _prune(keep=3):
    try:
        dirs = sorted((os.path.join(CACHE, d) for d in os.listdir(CACHE)), key=os.path.getmtime)
    except OSError:
        return
    for d in dirs[:-keep] if len(dirs) > keep else []:
        shutil.rmtree(d, ignore_errors=True)


def _fetch(api, path, is_dir, local, budget):
    if is_dir:
        os.makedirs(local, exist_ok=True)
        for e in api.get('/api/fs/list', path=path)['entries']:
            if e['type'] in ('file', 'dir'):
                _fetch(api, e['path'], e['type'] == 'dir', os.path.join(local, osdeps.safe_filename(e['name'])), budget)
        return
    st = api.get('/api/fs/stat', path=path)
    budget[0] -= st.get('size', 0)
    if budget[0] < 0:
        raise RuntimeError('more than %d GB' % (LIMIT >> 30))
    api.download(path, local)


def read():
    """What can be pasted: {'host': payload or None, 'local': [paths], 'text': str}."""
    md = _clip().mimeData()
    if md is None:
        return {'host': None, 'local': [], 'text': ''}
    local = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
    return {'host': _payload(md), 'local': [p for p in local if os.path.exists(p)], 'text': md.text() if md.hasText() else ''}


def has_paste():
    r = read()
    return bool(r['host'] or r['local'] or r['text'].strip())


def upload_tree(api, local, remote_dir, progress=None):
    """Upload a local file or folder into remote_dir (on the host). Returns the host path."""
    name = os.path.basename(local.rstrip('/\\'))
    dst = posixpath.join(remote_dir, name)
    if os.path.isdir(local):
        try:
            api.post('/api/fs/mkdir', {'path': dst})
        except Exception as e:  # noqa: BLE001 - already there is fine
            if getattr(e, 'status', 0) not in (409, 400):
                raise
        for n in sorted(os.listdir(local)):
            p = os.path.join(local, n)
            if os.path.isdir(p) or os.path.isfile(p):
                upload_tree(api, p, dst, progress)
    else:
        if progress:
            progress(name)
        api.upload(local, dst)
    return dst
