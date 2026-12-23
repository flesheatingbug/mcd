"""Files: a file manager for the host's file system (listings are data; nothing is streamed)."""
import hashlib
import os
import posixpath
import time

from PySide6.QtCore import QFileSystemWatcher, QObject, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QSplitter, QStackedWidget, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import clipboard, osdeps, tasks, theme
from ..config import CACHE_DIR
from ..wm import AppWindow
from .common import shown_path

TEXT_EXT = {'.txt', '.conf', '.cfg', '.ini', '.yml', '.yaml', '.json', '.toml', '.md', '.log', '.sh', '.py', '.env',
            '.service', '.timer', '.socket', '.list', '.xml', '.html', '.css', '.js', '.ts', '.rs', '.c', '.h', '.go',
            '.sql', '.csv', '.properties', '.rules', '.network', '.netdev', '.mount', '.desktop', '.php', '.rb', '.pl',
            '.lua', '.nginx', '.cnf', '.local', '.d', '.ps1', '.psm1', '.bat', '.cmd', '.reg', '.inf'}


def is_text(e):
    if (e.get('mime') or '').startswith('text/'):
        return True
    n = e['name']
    ext = os.path.splitext(n)[1].lower()
    if ext in TEXT_EXT:
        return True
    return (not ext or n.startswith('.')) and e.get('size', 0) < 2_000_000


class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn()
        a, b = self.data(0, Qt.UserRole), other.data(0, Qt.UserRole)
        da, db = a['type'] in ('dir', 'dirlink'), b['type'] in ('dir', 'dirlink')
        if da != db:
            return da and self.treeWidget().header().sortIndicatorOrder() == Qt.AscendingOrder
        if col == 1:
            return a['size'] < b['size']
        if col == 2:
            return a['mtime'] < b['mtime']
        return a['name'].lower() < b['name'].lower()


class LocalEdits(QObject):
    """Open a host file in a local app; when the local copy is saved, it is written back to the host."""

    def __init__(self, session):
        super().__init__(session)
        self.session = session
        self.watch = QFileSystemWatcher(self)
        self.watch.fileChanged.connect(self._changed)
        self.map = {}       # local path -> (host path, last mtime)
        self.pending = set()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._push)

    @staticmethod
    def for_session(session):
        if not hasattr(session, '_local_edits'):
            session._local_edits = LocalEdits(session)
        return session._local_edits

    def open(self, host_path, notify):
        d = os.path.join(CACHE_DIR, 'open', self.session.hc['id'], hashlib.sha1(host_path.encode()).hexdigest()[:12])
        os.makedirs(d, exist_ok=True)
        local = os.path.join(d, osdeps.safe_filename(posixpath.basename(host_path)))

        def done(_r, err):
            if err:
                return notify('Could not open %s: %s' % (host_path, getattr(err, 'message', err)))
            self.map[local] = (host_path, os.path.getmtime(local))
            if local not in self.watch.files():
                self.watch.addPath(local)
            QDesktopServices.openUrl(QUrl.fromLocalFile(local))
            notify('Opened %s in a local app. Saving it there saves it on the host.' % posixpath.basename(host_path))
        tasks.run(lambda: self.session.api.download(host_path, local), done)

    def _changed(self, local):
        if local in self.map:
            self.pending.add(local)
            self.timer.start(800)
        if os.path.exists(local) and local not in self.watch.files():
            self.watch.addPath(local)  # editors that replace the file drop the watch

    def _push(self):
        for local in list(self.pending):
            self.pending.discard(local)
            host_path, mt = self.map[local]
            try:
                m = os.path.getmtime(local)
            except OSError:
                continue
            if m == mt:
                continue
            self.map[local] = (host_path, m)
            tasks.run(lambda l=local, h=host_path: self.session.api.upload(l, h), None)


class FilesApp(AppWindow):
    app_id = 'files'
    title = 'Files'
    keywords = ('file', 'folder', 'nautilus', 'browse', 'explorer')
    default_size = (980, 620)

    def __init__(self, desk, path=None):
        super().__init__(desk)
        self.hist, self.fwd = [], []
        self.path = None
        self.show_hidden = False
        self.bin_name = 'Recycle Bin' if desk.windows_look else 'Trash'
        self.entries = []
        hb = self.header
        self.back = self._hbtn('‹', 'Back', self.go_back)
        self.forward = self._hbtn('›', 'Forward', self.go_forward)
        self.up = self._hbtn('↑', 'Parent folder', self.go_up)
        for b in (self.back, self.forward, self.up):
            hb.add_start(b)
        self.pathbar = QLineEdit()
        self.pathbar.setMinimumWidth(320)
        self.pathbar.returnPressed.connect(lambda: self.go(self.pathbar.text().strip()))
        hb.add_start(self.pathbar)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter')
        self.filter.setFixedWidth(160)
        self.filter.textChanged.connect(self.populate)
        hb.add_end(self.filter)
        menu_btn = QToolButton()
        menu_btn.setText('☰')
        menu_btn.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(menu_btn)
        m.addAction('New Folder…', self.new_folder)
        m.addAction('Upload Files…', self.upload_dialog)
        m.addAction('Open Terminal Here', lambda: self.desk.open_app('terminal', cwd=self.path))
        m.addSeparator()
        self.hidden_act = m.addAction('Show Hidden Files', self.toggle_hidden)
        self.hidden_act.setCheckable(True)
        self.icons_act = m.addAction('Icon View', self.toggle_view)
        self.icons_act.setCheckable(True)
        m.addAction('Reload', self.reload)
        menu_btn.setMenu(m)
        hb.add_end(menu_btn)

        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        split = QSplitter()
        split.setHandleWidth(1)
        self.side = QListWidget()
        self.side.setObjectName('Sidebar')
        self.side.setIconSize(QSize(18, 18))
        self.side.itemClicked.connect(lambda it: self.go(it.data(Qt.UserRole)))
        split.addWidget(self.side)
        self.stack = QStackedWidget()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Name', 'Size', 'Modified'])
        self.tree.setRootIsDecorated(False)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setIconSize(QSize(22, 22))
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 100)
        self.tree.setColumnWidth(2, 160)
        self.tree.itemActivated.connect(lambda it, _c: self.activate_entry(it.data(0, Qt.UserRole)))
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(56, 56))
        self.grid.setGridSize(QSize(120, 100))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setWordWrap(True)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.itemActivated.connect(lambda it: self.activate_entry(it.data(Qt.UserRole)))
        for v in (self.tree, self.grid):
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(self.context_menu)
            v.setAcceptDrops(True)
            v.viewport().setAcceptDrops(True)
            v.viewport().installEventFilter(self)
            v.setDragDropMode(QAbstractItemView.DropOnly)
            self.stack.addWidget(v)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.stack, 1)
        self.statusline = QLabel()
        self.statusline.setObjectName('Muted')
        self.statusline.setContentsMargins(10, 4, 10, 4)
        rl.addWidget(self.statusline)
        split.addWidget(right)
        split.setSizes([200, 780])
        lay.addWidget(split)
        for seq, fn in (('F5', self.reload), ('Ctrl+L', self.pathbar.setFocus), ('Alt+Left', self.go_back),
                        ('Alt+Right', self.go_forward), ('Alt+Up', self.go_up), ('Backspace', self.go_up),
                        ('Delete', self.trash_sel), ('F2', self.rename_sel), ('Ctrl+C', lambda: self.set_clip('copy')),
                        ('Ctrl+X', lambda: self.set_clip('cut')), ('Ctrl+V', self.paste), ('Ctrl+H', self.toggle_hidden),
                        ('Ctrl+Shift+N', self.new_folder)):
            QShortcut(QKeySequence(seq), self, fn, context=Qt.WidgetWithChildrenShortcut)
        self.load_places()
        self.go(path or (self.session.last_info or {}).get('home') or '/', record=False)

    def _hbtn(self, text, tip, fn):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.clicked.connect(fn)
        return b

    def shown(self, path):
        return shown_path(self.desk, path)

    def notify(self, text):
        self.statusline.setText(text)

    # ---------------------------------------------------------------- navigation
    def load_places(self):
        def got(res, err):
            if err or not res:
                return
            self.side.clear()
            for p in res['places']:
                it = QListWidgetItem(theme.icon(p['icon']), p['name'])
                it.setData(Qt.UserRole, p['path'])
                self.side.addItem(it)
        self.session.get('/api/fs/places', got, owner=self, cache=True)

    def go(self, path, record=True):
        if not path:
            return
        prev = self.path

        def got(res, err):
            if err:
                self.pathbar.setText(self.shown(self.path or ''))
                if getattr(err, 'status', None) == 0:
                    return self.notify('%s was not synced before the host went offline.' % path)
                return self.error(err, 'Cannot open folder')
            if record and prev and prev != res['path']:
                self.hist.append(prev)
                self.fwd.clear()
            self.path = res['path']
            self.entries = res['entries']
            self.writable = res.get('writable', True)
            self.pathbar.setText(self.shown(self.path))
            self.set_title(posixpath.basename(self.path) or ('This PC' if self.desk.windows_look else '/'))
            self.back.setEnabled(bool(self.hist))
            self.forward.setEnabled(bool(self.fwd))
            self.up.setEnabled(self.path != '/')
            self.populate()
        self.notify('Loading…')
        self.session.get('/api/fs/list', got, owner=self, cache=True, path=path)

    def reload(self):
        if self.path:
            self.go(self.path, record=False)

    def go_back(self):
        if self.hist:
            self.fwd.append(self.path)
            self.go(self.hist.pop(), record=False)

    def go_forward(self):
        if self.fwd:
            self.hist.append(self.path)
            self.go(self.fwd.pop(), record=False)

    def go_up(self):
        if self.path and self.path != '/':
            self.go(posixpath.dirname(self.path))

    def toggle_hidden(self):
        self.show_hidden = not self.show_hidden
        self.hidden_act.setChecked(self.show_hidden)
        self.populate()

    def toggle_view(self):
        self.stack.setCurrentIndex(1 if self.stack.currentIndex() == 0 else 0)
        self.icons_act.setChecked(self.stack.currentIndex() == 1)

    def populate(self):
        f = self.filter.text().strip().lower()
        ents = [e for e in self.entries if (self.show_hidden or not (e.get('hidden') or e['name'].startswith('.'))) and (not f or f in e['name'].lower())]
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        self.grid.clear()
        for e in ents:
            ic = theme.file_icon(e)
            isdir = e['type'] in ('dir', 'dirlink')
            t = SortItem([e['name'], '' if isdir else theme.human(e['size']),
                          time.strftime('%d %b %Y  %H:%M', time.localtime(e['mtime'])) if e['mtime'] else ''])
            t.setIcon(0, ic)
            t.setData(0, Qt.UserRole, e)
            if e.get('owner'):
                t.setToolTip(0, '%s  %s:%s%s' % (e['mode'], e['owner'], e['group'], ('  → ' + e['target']) if e.get('target') else ''))
            self.tree.addTopLevelItem(t)
            g = QListWidgetItem(ic, e['name'])
            g.setData(Qt.UserRole, e)
            self.grid.addItem(g)
        self.tree.setSortingEnabled(True)
        self.grid.sortItems()
        hidden = len(self.entries) - len(ents)
        self.notify('%d items%s%s' % (len(ents), ' (%d hidden)' % hidden if hidden else '',
                                      '' if getattr(self, 'writable', True) else '  ·  read-only folder'))

    def selected(self):
        v = self.stack.currentWidget()
        if v is self.tree:
            return [it.data(0, Qt.UserRole) for it in self.tree.selectedItems()]
        return [it.data(Qt.UserRole) for it in self.grid.selectedItems()]

    # ---------------------------------------------------------------- opening
    def activate_entry(self, e):
        if e['type'] in ('dir', 'dirlink'):
            return self.go(e['path'])
        if is_text(e):
            self.desk.open_app('editor', path=e['path'])
        else:
            self.open_local(e)

    def open_local(self, e):
        LocalEdits.for_session(self.session).open(e['path'], self.notify)

    # ---------------------------------------------------------------- actions
    def _after(self, msg=None):
        def cb(res, err):
            if err:
                self.error(err)
            elif msg:
                self.notify(msg)
            self.reload()
        return cb

    def new_folder(self):
        name, ok = QInputDialog.getText(self, 'New Folder', 'Folder name')
        if ok and name.strip():
            self.session.post('/api/fs/mkdir', {'path': posixpath.join(self.path, name.strip())}, self._after(), self)

    def rename_sel(self):
        sel = self.selected()
        if len(sel) != 1:
            return
        e = sel[0]
        name, ok = QInputDialog.getText(self, 'Rename', 'New name', text=e['name'])
        if ok and name.strip() and name.strip() != e['name']:
            self.session.post('/api/fs/rename', {'src': e['path'], 'dst': posixpath.join(self.path, name.strip())},
                              self._after(), self)

    def trash_sel(self):
        for e in self.selected():
            self.session.post('/api/fs/trash', {'path': e['path']}, self._after('Moved to %s' % self.bin_name), self)

    def delete_sel(self):
        sel = self.selected()
        if not sel:
            return
        names = ', '.join(e['name'] for e in sel[:5]) + ('…' if len(sel) > 5 else '')
        if self.confirm('Delete permanently?', 'Permanently delete %s on %s? This cannot be undone.' % (names, self.session.hc['name']),
                        'Delete', destructive=True):
            for e in sel:
                self.session.post('/api/fs/delete', {'path': e['path']}, self._after('Deleted'), self)

    def set_clip(self, mode):
        sel = self.selected()
        if sel:
            clipboard.copy_host_files(self.session, mode, sel, self.notify)

    def paste(self):
        """Paste what is on the clipboard here: host files (copied on this or another host),
        files from this computer (copied in Dolphin, say), or text as a new file."""
        c = clipboard.read()
        p = c['host']
        same = p and p.get('host') == self.session.hc['id'] and p.get('account') == self.session.account()
        if same:
            for src in p['paths']:
                dst = posixpath.join(self.path, posixpath.basename(src))
                if p['mode'] == 'copy' and dst == src:
                    base, ext = os.path.splitext(posixpath.basename(src))
                    dst = posixpath.join(self.path, '%s (copy)%s' % (base, ext))
                elif dst == src:
                    continue
                self.session.post('/api/fs/copy' if p['mode'] == 'copy' else '/api/fs/rename', {'src': src, 'dst': dst},
                                  self._after(), self)
            if p['mode'] == 'cut':
                QGuiApplication.clipboard().clear()
            return
        if c['local']:
            return self.upload(c['local'])
        if p and not p.get('ready'):
            return self.notify('Still fetching the files from %s; paste again in a moment.' % p.get('host_name', 'the other host'))
        text = c['text']
        if text.strip():
            name = self._free_name('Pasted text.txt')
            tasks.run(lambda: self.session.api.put_bytes(posixpath.join(self.path, name), text.encode()),
                      lambda _r, err: (self.error(err) if err else self.notify('Pasted text into %s' % name), self.reload()), self)

    def _free_name(self, name):
        names = {e['name'] for e in getattr(self, 'entries', [])}
        base, ext = os.path.splitext(name)
        n, out = 2, name
        while out in names:
            out = '%s %d%s' % (base, n, ext)
            n += 1
        return out

    def download_sel(self):
        sel = [e for e in self.selected() if e['type'] == 'file']
        if not sel:
            return
        folder = QFileDialog.getExistingDirectory(self, 'Download to', osdeps.downloads_dir())
        if not folder:
            return
        for e in sel:
            dest = os.path.join(folder, osdeps.safe_filename(e['name']))
            self.notify('Downloading %s…' % e['name'])
            tasks.run(lambda e=e, d=dest: self.session.api.download(e['path'], d),
                      lambda _r, err, n=e['name']: self.error(err) if err else self.notify('Downloaded %s' % n), self)

    def upload_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, 'Upload to %s' % self.path, os.path.expanduser('~'))
        self.upload(files)

    def upload(self, files):
        target = self.path
        for f in files:
            name = os.path.basename(f.rstrip('/'))
            self.notify('Uploading %s…' % name)
            tasks.run(lambda f=f: clipboard.upload_tree(self.session.api, f, target),
                      lambda _r, err, n=name: (self.error(err) if err else self.notify('Uploaded %s' % n), self.reload()), self)

    def properties(self, e):
        txt = 'Name: %(name)s\nPath: %(shown)s\nType: %(type)s\nSize: %(hsize)s\n'
        if e.get('owner'):
            txt += 'Permissions: %(mode)s\nOwner: %(owner)s:%(group)s\n'
        txt = (txt + 'Modified: %(when)s') % dict(e, shown=self.shown(e['path']), hsize=theme.human(e['size']),
                                                  when=time.strftime('%c', time.localtime(e['mtime'])))
        if e.get('target'):
            txt += '\nLink to: ' + e['target']
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self, e['name'], txt)

    def context_menu(self, pos):
        sel = self.selected()
        m = QMenu(self)
        if sel:
            e = sel[0]
            if len(sel) == 1:
                m.addAction('Open', lambda: self.activate_entry(e))
                if e['type'] == 'file':
                    m.addAction('Open With Local App', lambda: self.open_local(e))
                    m.addAction('Open in Text Editor', lambda: self.desk.open_app('editor', path=e['path']))
                if e['type'] in ('dir', 'dirlink'):
                    m.addAction('Open in Terminal', lambda: self.desk.open_app('terminal', cwd=e['path']))
                m.addSeparator()
            if any(x['type'] == 'file' for x in sel):
                m.addAction('Download…', self.download_sel)
            m.addAction('Copy', lambda: self.set_clip('copy'))
            m.addAction('Copy Path', lambda: QGuiApplication.clipboard().setText('\n'.join(self.shown(x['path']) for x in sel)))
            m.addAction('Cut', lambda: self.set_clip('cut'))
            if len(sel) == 1:
                m.addAction('Rename…', self.rename_sel)
            m.addSeparator()
            m.addAction('Move to %s' % self.bin_name, self.trash_sel)
            m.addAction('Delete Permanently…', self.delete_sel)
            if len(sel) == 1:
                m.addSeparator()
                m.addAction('Properties', lambda: self.properties(e))
        else:
            m.addAction('New Folder…', self.new_folder)
            m.addAction('Upload Files…', self.upload_dialog)
            p = m.addAction('Paste', self.paste)
            p.setEnabled(clipboard.has_paste())
            m.addAction('Open Terminal Here', lambda: self.desk.open_app('terminal', cwd=self.path))
            m.addSeparator()
            m.addAction('Reload', self.reload)
        m.exec(self.stack.currentWidget().viewport().mapToGlobal(pos))

    # drag local files in to upload
    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (ev.Type.DragEnter, ev.Type.DragMove) and ev.mimeData().hasUrls():
            ev.acceptProposedAction()
            return True
        if t == ev.Type.Drop and ev.mimeData().hasUrls():
            self.upload([u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()])
            ev.acceptProposedAction()
            return True
        return super().eventFilter(obj, ev)
