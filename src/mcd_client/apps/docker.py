"""Docker: containers (grouped by compose project), images, logs and a shell in a container."""
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QLineEdit, QTabWidget, QVBoxLayout, QWidget

from .. import theme
from ..wm import AppWindow
from .common import Item, Table, TextViewer, button, row, tool

STATE_COL = {'running': '#26a269', 'exited': '#c01c28', 'paused': '#e5a50a', 'restarting': '#e5a50a',
             'created': '#77767b', 'dead': '#c01c28'}


class DockerApp(AppWindow):
    app_id = 'docker'
    title = 'Containers'
    keywords = ('docker', 'container', 'compose', 'image')
    needs = 'docker'
    single = True
    default_size = (1000, 600)

    def __init__(self, desk):
        super().__init__(desk)
        self.header.add_start(tool('↻', self.refresh, 'Refresh'))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter')
        self.filter.setFixedWidth(180)
        self.filter.textChanged.connect(self.render)
        self.header.add_end(self.filter)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        # containers
        cw = QWidget()
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.ct = Table(['Name', 'Project', 'Image', 'State', 'Status', 'Ports'], stretch=2)
        self.ct.setColumnWidth(0, 200)
        self.ct.setColumnWidth(1, 120)
        self.ct.setColumnWidth(3, 90)
        self.ct.setColumnWidth(4, 160)
        self.ct.setColumnWidth(5, 170)
        self.ct.itemSelectionChanged.connect(self.sel_changed)
        self.ct.itemDoubleClicked.connect(lambda *_: self.logs())
        cl.addWidget(self.ct, 1)
        self.b_start = button('Start', lambda: self.act('start'))
        self.b_stop = button('Stop', lambda: self.act('stop'))
        self.b_restart = button('Restart', lambda: self.act('restart'))
        self.b_logs = button('Logs', self.logs)
        self.b_shell = button('Shell', self.shell, tip='Open a terminal inside the container')
        self.b_inspect = button('Inspect', self.inspect)
        self.b_remove = button('Remove…', self.remove, 'destructive')
        self.summary = QLabel()
        self.summary.setObjectName('Muted')
        cl.addWidget(row(self.b_start, self.b_stop, self.b_restart, self.b_logs, self.b_shell, self.b_inspect, None,
                         self.summary, self.b_remove))
        self.tabs.addTab(cw, 'Containers')
        # images
        iw = QWidget()
        il = QVBoxLayout(iw)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(0)
        self.it = Table(['Repository:Tag', 'ID', 'Size', 'Created'], stretch=0)
        il.addWidget(self.it, 1)
        il.addWidget(row(None, button('Remove Image…', self.remove_image, 'destructive')))
        self.tabs.addTab(iw, 'Images')
        self.containers, self.images = [], []
        self.sel_changed()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(5000)
        self.refresh()

    def refresh(self):
        def gc(res, err):
            if err:
                self.summary.setText(getattr(err, 'message', str(err)))
                return
            self.containers = res['containers']
            self.render()

        def gi(res, err):
            if not err:
                self.images = res['images']
                self.render()
        self.session.get('/api/docker/containers', gc, owner=self, cache=True)
        if self.tabs.currentIndex() == 1 or not self.images:
            self.session.get('/api/docker/images', gi, owner=self, cache=True)

    def render(self):
        f = self.filter.text().strip().lower()
        rows = []
        for c in self.containers:
            if f and f not in (c['name'] + c['image'] + (c['project'] or '')).lower():
                continue
            rows.append((c, [Item(c['name']), Item(c['project'] or ''), Item(c['image']),
                             Item(c['state'], color=STATE_COL.get(c['state'])), Item(c['status']),
                             Item(', '.join(c['ports']))]))
        self.ct.fill(rows, keep_key=lambda d: d['id'])
        run = sum(1 for c in self.containers if c['state'] == 'running')
        self.summary.setText('%d running, %d stopped' % (run, len(self.containers) - run))
        irows = []
        for i in self.images:
            if f and f not in ' '.join(i['tags']).lower():
                continue
            irows.append((i, [Item(', '.join(i['tags'])), Item(i['id']), Item(theme.human(i['size']), i['size']),
                              Item(time.strftime('%Y-%m-%d', time.localtime(i['created'])), i['created'])]))
        self.it.fill(irows, keep_key=lambda d: d['id'])
        self.sel_changed()

    def sel_changed(self):
        c = self.ct.current_data()
        running = bool(c and c['state'] == 'running')
        self.b_start.setEnabled(bool(c) and not running)
        for b in (self.b_stop, self.b_restart, self.b_shell):
            b.setEnabled(running)
        for b in (self.b_logs, self.b_remove, self.b_inspect):
            b.setEnabled(bool(c))

    def act(self, action):
        c = self.ct.current_data()
        if not c:
            return
        self.summary.setText('%s %s…' % (action.capitalize(), c['name']))
        self.session.post('/api/docker/action', {'id': c['id'], 'action': action},
                          lambda r, e: (self.error(e) if e else None, self.refresh()), self)

    def remove(self):
        c = self.ct.current_data()
        if c and self.confirm('Remove container?', 'Remove %s? Its data that is not in a volume is lost.' % c['name'],
                              'Remove', destructive=True):
            self.act('remove')

    def remove_image(self):
        i = self.it.current_data()
        if i and self.confirm('Remove image?', 'Remove image %s?' % ', '.join(i['tags']), 'Remove', destructive=True):
            self.session.post('/api/docker/image/remove', {'id': i['id']},
                              lambda r, e: (self.error(e) if e else None, self.refresh()), self)

    def logs(self):
        c = self.ct.current_data()
        if not c:
            return

        def load(view):
            self.session.get('/api/docker/logs', lambda r, e: view.set_text(r['text'] if r else str(e)),
                             owner=view, id=c['id'], tail=1000)
        self.desk.show_window(TextViewer(self.desk, 'Logs: ' + c['name'], load))

    def inspect(self):
        c = self.ct.current_data()
        if not c:
            return
        import json

        def load(view):
            self.session.get('/api/docker/inspect', lambda r, e: view.set_text(json.dumps(r, indent=2) if r else str(e)),
                             owner=view, id=c['id'])
        self.desk.show_window(TextViewer(self.desk, 'Inspect: ' + c['name'], load))

    def shell(self):
        c = self.ct.current_data()
        if c:
            self.desk.open_app('terminal', title='Shell: ' + c['name'],
                               command=('' if self.desk.windows_look else 'exec ') + "docker exec -it %s sh -c 'command -v bash >/dev/null && exec bash || exec sh'" % c['id'])
