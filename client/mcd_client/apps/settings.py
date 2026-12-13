"""Settings: about this host, paired clients, and this client's own settings."""
import time

from PySide6.QtWidgets import QFormLayout, QLabel, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from .. import theme
from ..settings_form import ClientSettingsForm
from ..wm import AppWindow
from .common import Item, Table, button, row


def _uptime(s):
    d, s = divmod(int(s), 86400)
    h, s = divmod(s, 3600)
    return ('%d days, ' % d if d else '') + '%d hours, %d minutes' % (h, s // 60)


class SettingsApp(AppWindow):
    app_id = 'settings'
    title = 'Settings'
    keywords = ('about', 'system', 'info', 'clients', 'resolution', 'preferences')
    single = True
    default_size = (760, 560)

    def __init__(self, desk):
        super().__init__(desk)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        self.about = QWidget()
        self.form = QFormLayout(self.about)
        self.form.setContentsMargins(24, 18, 24, 18)
        self.form.setVerticalSpacing(10)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(self.about)
        self.tabs.addTab(sa, 'About')
        cw = QWidget()
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        self.clients = Table(['Client', 'Last seen', 'From'], stretch=0)
        cl.addWidget(self.clients, 1)
        cl.addWidget(row(QLabel('Devices that can open this host. Pair new ones with "mcd-host pair" on the host.'), None,
                         button('Remove Access…', self.revoke, 'destructive')))
        self.tabs.addTab(cw, 'Paired Devices')
        self.tabs.addTab(ClientSettingsForm(desk.cfg, desk), 'This Computer')
        self.render(self.session.last_info or {})
        self.session.info.connect(self.render)
        self.session.sync()
        self.load_clients()

    def render(self, i):
        while self.form.rowCount():
            self.form.removeRow(0)
        if not i:
            self.form.addRow(QLabel('No information yet.'))
            return
        o = i['os']
        big = QLabel('<span style="font-size:20pt;font-weight:600">%s</span><br>%s' % (i['hostname'], o['pretty']))
        self.form.addRow(big)
        mem = i['memory']
        rows = [('Operating system', '%s %s (%s)' % (o['name'], o['version'], o['codename']) if o['codename'] else o['pretty']),
                ('Kernel', '%s (%s)' % (o['kernel'], o['arch'])), ('Desktop', i.get('desktop') or 'None (headless)'),
                ('Processor', '%s × %d' % (i['cpu']['model'], i['cpu']['cores'])), ('Memory', theme.human(mem['total'])),
                ('Disk', ', '.join('%s %s' % (d['mount'], theme.human(d['total'])) for d in i['disks'])),
                ('Uptime', _uptime(i['uptime'])), ('Agent', 'mcd-host %s, running as %s' % (i['agent']['version'], i['agent']['user'])),
                ('Features', ', '.join(k for k, v in i['features'].items() if v) + ('' if i['features'].get('packages') is None else ' (%s)' % i['features']['packages']))]
        for n in i.get('network', []):
            rows.append(('Network %s' % n['name'], '%s  %s' % (n['state'], ', '.join(n['addrs']) or '—')))
        rows.append(('Connection', ('via relay ' + self.session.hc['relay']['url']) if self.session.hc.get('relay') else 'direct to ' + self.session.hc['address']))
        rows.append(('Certificate', self.session.hc.get('fingerprint', '')[:47] + '…'))
        for k, v in rows:
            lab = QLabel(v)
            lab.setWordWrap(True)
            self.form.addRow('<b>%s</b>' % k, lab)

    def load_clients(self):
        def got(res, err):
            if err:
                return
            me = res['you']
            rows = []
            for c in res['clients']:
                seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c['last_seen'] else 'never'
                rows.append((c, [Item(c['name'] + ('  (this computer)' if c['id'] == me else '')), Item(seen, c['last_seen'] or 0),
                                 Item(c['last_addr'] or '')]))
            self.clients.fill(rows)
        self.session.get('/api/clients', got, owner=self)

    def revoke(self):
        c = self.clients.current_data()
        if c and self.confirm('Remove access?', 'Remove %s? It will have to pair again.' % c['name'], 'Remove', True):
            self.session.post('/api/clients/revoke', {'id': c['id']}, lambda r, e: (self.error(e) if e else None, self.load_clients()), self)
