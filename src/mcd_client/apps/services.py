"""Services: systemd units with start/stop/restart/enable/disable and the journal."""
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QVBoxLayout

from ..wm import AppWindow
from .common import Item, Table, TextViewer, button, row, tool

ACTIVE_COL = {'active': '#26a269', 'failed': '#c01c28', 'activating': '#e5a50a', 'deactivating': '#e5a50a'}


class ServicesApp(AppWindow):
    app_id = 'services'
    title = 'Services'
    keywords = ('systemd', 'service', 'daemon', 'unit', 'journal', 'windows services')
    needs = 'systemd'
    single = True
    default_size = (1000, 620)

    def __init__(self, desk):
        super().__init__(desk)
        self.header.add_start(tool('↻', self.refresh, 'Refresh'))
        self.mode_box = QComboBox()
        self.mode_box.addItems(['Loaded', 'Running', 'Failed', 'All'])
        self.mode_box.currentIndexChanged.connect(self.render)
        self.header.add_start(self.mode_box)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter')
        self.filter.setFixedWidth(180)
        self.filter.textChanged.connect(self.render)
        self.header.add_end(self.filter)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.t = Table(['Service', 'Description', 'Active', 'State', 'Startup'], stretch=1)
        self.t.setColumnWidth(0, 260)
        self.t.setColumnWidth(2, 90)
        self.t.setColumnWidth(3, 90)
        self.t.setColumnWidth(4, 90)
        self.t.itemSelectionChanged.connect(self.sel_changed)
        self.t.itemDoubleClicked.connect(lambda *_: self.journal())
        lay.addWidget(self.t, 1)
        self.btns = {a: button(a.capitalize(), lambda _=False, a=a: self.act(a)) for a in ('start', 'stop', 'restart', 'enable', 'disable')}
        self.b_journal = button('Events' if desk.windows_look else 'Journal', self.journal)
        self.b_status = button('Status', self.status_view)
        self.summary = QLabel()
        self.summary.setObjectName('Muted')
        lay.addWidget(row(*self.btns.values(), self.b_status, self.b_journal, None, self.summary))
        self.items = []
        self.sel_changed()
        self.refresh()

    def refresh(self):
        def got(res, err):
            if err:
                return self.summary.setText(getattr(err, 'message', str(err)))
            self.items = res['services']
            self.render()
        self.session.get('/api/services', got, owner=self, cache=True)

    def render(self):
        f = self.filter.text().strip().lower()
        mode = self.mode_box.currentText()
        rows = []
        for s in self.items:
            if mode == 'Loaded' and s['load'] != 'loaded':
                continue
            if mode == 'Running' and s['sub'] != 'running':
                continue
            if mode == 'Failed' and s['active'] != 'failed':
                continue
            if f and f not in (s['name'] + s['description']).lower():
                continue
            rows.append((s, [Item(s['name']), Item(s['description']), Item(s['active'], color=ACTIVE_COL.get(s['active'])),
                             Item(s['sub']), Item(s['enabled'])]))
        self.t.fill(rows, keep_key=lambda d: d['name'])
        failed = sum(1 for s in self.items if s['active'] == 'failed')
        running = sum(1 for s in self.items if s['sub'] == 'running')
        self.summary.setText('%d running%s' % (running, ', %d failed' % failed if failed else ''))
        self.sel_changed()

    def sel_changed(self):
        s = self.t.current_data()
        active = bool(s and s['active'] in ('active', 'activating'))
        self.btns['start'].setEnabled(bool(s) and not active)
        self.btns['stop'].setEnabled(active)
        self.btns['restart'].setEnabled(bool(s))
        self.btns['enable'].setEnabled(bool(s) and s['enabled'] == 'disabled')
        self.btns['disable'].setEnabled(bool(s) and s['enabled'] == 'enabled')
        self.b_journal.setEnabled(bool(s))
        self.b_status.setEnabled(bool(s))

    def act(self, action):
        s = self.t.current_data()
        if not s:
            return
        if action in ('stop', 'disable') and s['name'] in ('mcd-host.service', 'ssh.service', 'sshd.service', 'docker.service'):
            if not self.confirm('Are you sure?', '%s %s on %s? You may lose access to the host.' % (action.capitalize(), s['name'], self.session.hc['name']),
                                action.capitalize(), destructive=True):
                return
        self.summary.setText('%s %s…' % (action.capitalize(), s['name']))
        self.session.post('/api/services/action', {'name': s['name'], 'action': action},
                          lambda r, e: (self.error(e) if e else None, self.refresh()), self)

    def journal(self):
        s = self.t.current_data()
        if not s:
            return

        def load(view):
            self.session.get('/api/services/journal', lambda r, e: view.set_text(r['text'] if r else str(e)),
                             owner=view, name=s['name'], lines=1000)
        self.desk.show_window(TextViewer(self.desk, self.b_journal.text() + ': ' + s['name'], load))

    def status_view(self):
        s = self.t.current_data()
        if not s:
            return

        def load(view):
            self.session.get('/api/services/status', lambda r, e: view.set_text(r['text'] if r else str(e)),
                             owner=view, name=s['name'])
        self.desk.show_window(TextViewer(self.desk, 'Status: ' + s['name'], load))
