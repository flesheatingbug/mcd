"""Software: installed packages, updates and search/install through the host's package manager."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QLineEdit, QTabWidget, QVBoxLayout, QWidget

from .. import theme
from ..wm import AppWindow
from .common import Item, Table, TextViewer, button, row, tool


class SoftwareApp(AppWindow):
    app_id = 'software'
    title = 'Software'
    keywords = ('apt', 'package', 'install', 'update', 'upgrade', 'pacman', 'winget', 'program')
    needs = 'packages'
    single = True
    default_size = (980, 620)

    def __init__(self, desk):
        super().__init__(desk)
        self.header.add_start(tool('↻', self.refresh, 'Refresh'))
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        # installed
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        self.ifilter = QLineEdit()
        self.ifilter.setPlaceholderText('Filter installed packages')
        self.ifilter.textChanged.connect(self.render_installed)
        l.addWidget(row(self.ifilter))
        self.inst = Table(['Package', 'Version', 'Size', 'Summary'], stretch=3)
        self.inst.setColumnWidth(0, 220)
        self.inst.setColumnWidth(1, 200)
        l.addWidget(self.inst, 1)
        self.icount = QLabel()
        self.icount.setObjectName('Muted')
        l.addWidget(row(self.icount, None, button('Remove…', self.remove, 'destructive')))
        self.tabs.addTab(w, 'Installed')
        # updates
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        self.upd = Table(['Package', 'Installed', 'Available'], stretch=0)
        l.addWidget(self.upd, 1)
        self.ucount = QLabel()
        self.ucount.setObjectName('Muted')
        l.addWidget(row(self.ucount, None, button('Check for Updates', lambda: self.job('refresh')),
                        button('Update All', lambda: self.job('upgrade'), 'suggested')))
        self.tabs.addTab(w, 'Updates')
        # search
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        self.q = QLineEdit()
        self.q.setPlaceholderText('Search packages and press Enter')
        self.q.returnPressed.connect(self.search)
        l.addWidget(row(self.q))
        self.found = Table(['Package', 'Summary'], stretch=1)
        self.found.setColumnWidth(0, 240)
        l.addWidget(self.found, 1)
        l.addWidget(row(None, button('Install', self.install, 'suggested')))
        self.tabs.addTab(w, 'Search')
        self.installed = []
        self.refresh()

    def refresh(self):
        def gi(res, err):
            if err:
                return self.icount.setText(getattr(err, 'message', str(err)))
            self.installed = res['packages']
            self.set_title('Software (%s)' % res['manager'])
            self.render_installed()

        def gu(res, err):
            if err:
                return self.ucount.setText(getattr(err, 'message', str(err)))
            self.upd.fill([(p, [Item(p['name']), Item(p['old']), Item(p['new'])]) for p in res['packages']])
            self.ucount.setText('%d updates available' % len(res['packages']) if res['packages'] else 'Up to date')
        self.session.get('/api/packages/installed', gi, owner=self, cache=True)
        self.session.get('/api/packages/upgradable', gu, owner=self, cache=True)

    def render_installed(self):
        f = self.ifilter.text().strip().lower()
        rows = [(p, [Item(p['name']), Item(p['version']), Item(theme.human(p['size']) if p['size'] else '', p['size']), Item(p['summary'])])
                for p in self.installed if not f or f in p['name'].lower() or f in p['summary'].lower()]
        self.inst.fill(rows, keep_key=lambda d: d['name'])
        self.icount.setText('%d packages installed' % len(self.installed))

    def search(self):
        def got(res, err):
            if err:
                return self.error(err, 'Search failed')
            self.found.fill([(p, [Item(p['name']), Item(p['summary'])]) for p in res['packages']])
        self.session.get('/api/packages/search', got, owner=self, q=self.q.text())

    def install(self):
        names = [p['name'] for p in self.found.selected_data()]
        if names and self.confirm('Install?', 'Install %s on %s?' % (', '.join(names), self.session.hc['name']), 'Install'):
            self.job('install', names)

    def remove(self):
        names = [p['name'] for p in self.inst.selected_data()]
        if names and self.confirm('Remove?', 'Remove %s from %s?' % (', '.join(names), self.session.hc['name']), 'Remove', destructive=True):
            self.job('remove', names)

    def job(self, action, names=()):
        if action == 'upgrade' and not self.confirm('Update all?', 'Install all available updates on %s?' % self.session.hc['name'], 'Update All'):
            return

        def started(res, err):
            if err:
                return self.error(err)
            JobWindow.open(self.desk, res, on_done=self.refresh)
        self.session.post('/api/packages/action', {'action': action, 'packages': list(names)}, started, self)


class JobWindow(TextViewer):
    """Follows a host job's output until it finishes."""

    @classmethod
    def open(cls, desk, job, on_done=None):
        w = cls(desk, job, on_done)
        desk.show_window(w)
        return w

    def __init__(self, desk, job, on_done):
        self.job = job
        self.out = ''
        self.lines = 0
        self.on_done = on_done
        super().__init__(desk, job['title'] + '…', lambda v: None)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)

    def poll(self):
        def got(res, err):
            if err:
                return
            self.out += res['text']
            self.lines = res['lines']
            self.set_text(self.out)
            if res['done']:
                self.timer.stop()
                self.set_title('%s: %s' % (self.job['title'], 'done' if res['code'] == 0 else 'failed (exit %s)' % res['code']))
                if self.on_done:
                    self.on_done()
        self.session.get('/api/jobs/%d' % self.job['id'], got, owner=self, since=self.lines)
