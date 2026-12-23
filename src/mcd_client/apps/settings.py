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
        self.clients = Table(['Device', 'May act as', 'Last seen', 'From'], stretch=0)
        self.clients.setColumnWidth(0, 220)
        self.clients.setColumnWidth(1, 180)
        cl.addWidget(self.clients, 1)
        self.dev_note = QLabel('Devices that can open this host.')
        self.dev_note.setObjectName('Muted')
        self.b_code = button('Pairing Code…', self.pair_code)
        self.b_acc = button('Accounts…', self.edit_accounts)
        cl.addWidget(row(self.dev_note, None, self.b_code, self.b_acc, button('Remove Access…', self.revoke, 'destructive')))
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
                ('Kernel', '%s (%s)' % (o['kernel'], o['arch'])), ('Desktop', {'windows': 'Windows'}.get(i.get('desktop'), i.get('desktop') or 'None (headless)')),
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
            self.manager = bool(res.get('manager'))
            rows = []
            for c in res['clients']:
                seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c['last_seen'] else 'never'
                acc = (c.get('accounts') or '*').replace('*', 'any account').replace(',', ', ')
                rows.append((c, [Item(c['name'] + ('  (this computer)' if c['id'] == me else '')),
                                 Item(acc, color='#c01c28' if 'root' in acc or 'any' in acc else None),
                                 Item(seen, c['last_seen'] or 0), Item(c['last_addr'] or '')]))
            self.clients.fill(rows)
            self.b_code.setEnabled(self.manager)
            self.b_acc.setEnabled(self.manager)
            self.dev_note.setText('Devices that can open this host, and which accounts they may act as.' if self.manager else
                                  'Only devices allowed to act as root can see and manage the others.')
        self.session.get('/api/clients', got, owner=self)

    def _pick_accounts(self, title, text, current):
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox
        names = ((self.session.last_info or {}).get('account') or {}).get('allowed') or []
        cur = set((current or '').split(','))
        d = QDialog(self)
        d.setWindowTitle(title)
        v = QVBoxLayout(d)
        v.addWidget(QLabel(text))
        anyb = QCheckBox('Any account on this host')
        anyb.setChecked('*' in cur)
        v.addWidget(anyb)
        boxes = []
        for n in names:
            b = QCheckBox(n + ('   (administrator: full control)' if n == 'root' else ''))
            b.setChecked(n in cur)
            b.setProperty('acct', n)
            anyb.toggled.connect(lambda on, b=b: b.setEnabled(not on))
            b.setEnabled('*' not in cur)
            boxes.append(b)
            v.addWidget(b)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if not d.exec():
            return None
        if anyb.isChecked():
            return '*'
        return ','.join(b.property('acct') for b in boxes if b.isChecked()) or None

    def edit_accounts(self):
        c = self.clients.current_data()
        if not c:
            return
        acc = self._pick_accounts('Accounts for %s' % c['name'], 'Which accounts may <b>%s</b> act as on this host?' % c['name'],
                                  c.get('accounts') or '*')
        if acc:
            self.session.post('/api/clients/accounts', {'id': c['id'], 'accounts': acc},
                              lambda r, e: (self.error(e) if e else None, self.load_clients()), self)

    def pair_code(self):
        acc = self._pick_accounts('New pairing code', 'The new device may act as:', self.session.account() or '')
        if not acc:
            return

        def got(r, e):
            if e:
                return self.error(e)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, 'Pairing code', '<p style="font-size:22px; letter-spacing:3px"><b>%s %s</b></p>'
                                    '<p>Valid %d minutes, one use. The new device may act as %s.</p>'
                                    '<p>Address: %s<br>Fingerprint: <code>%s</code></p>'
                                    % (r['code'][:3], r['code'][3:], r['minutes'], r['accounts'].replace('*', 'any account'),
                                       self.session.hc['address'], self.session.hc.get('fingerprint', '')))
        self.session.post('/api/pair/code', {'accounts': acc}, got, self)

    def revoke(self):
        c = self.clients.current_data()
        if c and self.confirm('Remove access?', 'Remove %s? It will have to pair again.' % c['name'], 'Remove', True):
            self.session.post('/api/clients/revoke', {'id': c['id']}, lambda r, e: (self.error(e) if e else None, self.load_clients()), self)
