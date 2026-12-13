"""Sign this client in to an mcd relay (password + one-time code, or a pairing code) and add its hosts."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QRadioButton, QStackedWidget, QVBoxLayout, QWidget)

from . import net, tasks


class RelayDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.added = []
        self.relay = None  # {'url', 'token', 'username'}
        self.setWindowTitle('Add hosts from a relay')
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.next = self.buttons.addButton('Sign in', QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.step)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

        # page 0: sign in
        p0 = QWidget()
        f = QFormLayout(p0)
        self.known = QComboBox()
        self.known.addItem('Sign in to a relay…', None)
        for r in cfg.relays:
            self.known.addItem('%s (%s)' % (r['url'], r['username']), r)
        self.known.currentIndexChanged.connect(self._known_changed)
        if cfg.relays:
            f.addRow('Relay', self.known)
        self.url = QLineEdit()
        self.url.setPlaceholderText('https://mcd.example.com')
        f.addRow('Relay address', self.url)
        self.by_pw = QRadioButton('Sign in with my account')
        self.by_code = QRadioButton('Use a pairing code from the relay\'s Devices page')
        self.by_pw.setChecked(True)
        f.addRow('', self.by_pw)
        f.addRow('', self.by_code)
        self.user = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.otp = QLineEdit()
        self.otp.setPlaceholderText('123456, or a recovery code')
        self.code = QLineEdit()
        self.code.setPlaceholderText('1234-5678')
        self.rows = {}
        for label, w in (('User name', self.user), ('Password', self.pw), ('Authenticator code', self.otp), ('Pairing code', self.code)):
            f.addRow(label, w)
            self.rows[w] = f.labelForField(w)
        self.by_pw.toggled.connect(self._mode)
        self._mode()
        self._show_otp(False)
        self.pages.addWidget(p0)

        # page 1: pick hosts
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        self.who = QLabel()
        l1.addWidget(self.who)
        self.list = QListWidget()
        l1.addWidget(self.list)
        self.pages.addWidget(p1)
        if cfg.relays:
            self.known.setCurrentIndex(1)

    def _known_changed(self):
        r = self.known.currentData()
        for w in (self.url, self.by_pw, self.by_code, self.user, self.pw, self.code):
            w.setEnabled(r is None)
        self.next.setText('Sign in' if r is None else 'Show hosts')
        if r:
            self.url.setText(r['url'])
            self.user.setText(r['username'])

    def _mode(self):
        pw = self.by_pw.isChecked()
        for w in (self.user, self.pw):
            w.setVisible(pw)
            self.rows[w].setVisible(pw)
        self.code.setVisible(not pw)
        self.rows[self.code].setVisible(not pw)

    def _show_otp(self, on):
        self.otp.setVisible(on)
        self.rows[self.otp].setVisible(on)

    def _url(self):
        u = self.url.text().strip().rstrip('/')
        return u if '://' in u else 'https://' + u

    def say(self, text, bad=False):
        self.msg.setText('<span style="color:%s">%s</span>' % ('#c01c28' if bad else 'gray', text))

    def step(self):
        if self.pages.currentIndex() == 1:
            return self.add_selected()
        self.next.setEnabled(False)
        known = self.known.currentData() if self.cfg.relays else None
        if known:
            self.relay = known
            return self.load_hosts()
        url, device = self._url(), self.cfg.settings['client_name']
        self.say('Signing in…')
        if self.by_pw.isChecked():
            otp = self.otp.text().strip()
            rec = otp if '-' in otp or len(otp) > 8 else ''
            fn = lambda: net.relay_login(url, self.user.text().strip(), self.pw.text(), device, '' if rec else otp, rec)
        else:
            fn = lambda: net.relay_pair(url, self.code.text().strip(), device)

        def done(r, err):
            self.next.setEnabled(True)
            if err:
                if getattr(err, 'need_totp', False):
                    self._show_otp(True)
                    self.otp.setFocus()
                return self.say(getattr(err, 'message', str(err)), bad=not getattr(err, 'need_totp', False) or bool(self.otp.text()))
            self.relay = {'url': url, 'token': r['token'], 'username': r['user']['username']}
            self.cfg.relays = [x for x in self.cfg.relays if x['url'] != url] + [self.relay]
            self.cfg.save()
            self.load_hosts()
        tasks.run(fn, done, self)

    def load_hosts(self):
        self.say('Loading hosts…')

        def done(r, err):
            self.next.setEnabled(True)
            if err:
                if getattr(err, 'status', 0) == 401:
                    self.cfg.relays = [x for x in self.cfg.relays if x['url'] != self.relay['url']]
                    self.cfg.save()
                    self.known.setCurrentIndex(0)
                    return self.say('This computer was signed out of the relay. Sign in again.', True)
                return self.say(getattr(err, 'message', str(err)), True)
            self.list.clear()
            have = {(h.get('relay') or {}).get('url', '') + '|' + h['address'] for h in self.cfg.hosts}
            for host in r['hosts']:
                already = (self.relay['url'] + '|' + host['address']) in have
                it = QListWidgetItem('%s   %s · %s%s%s' % ('●' if host['online'] else '○', host['name'], host['os'] or '',
                                                         '' if host['online'] else ' · offline', ' · already added' if already else ''))
                it.setData(Qt.UserRole, host)
                it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled if not already else Qt.NoItemFlags)
                it.setCheckState(Qt.Checked if not already and host['online'] else Qt.Unchecked)
                self.list.addItem(it)
            self.who.setText('Signed in to <b>%s</b> as <b>%s</b>. Pick the hosts to add:' % (self.relay['url'], r['user']['username']))
            if not r['hosts']:
                self.who.setText('No hosts are shared with %s on this relay yet. An administrator can give access on the Users page.' % r['user']['username'])
            self.pages.setCurrentIndex(1)
            self.next.setText('Add selected')
            self.say('Each host is paired end to end: the relay only makes a one-time code and passes the connection through.')
        tasks.run(lambda: net.relay_me(self.relay['url'], self.relay['token']), done, self)

    def add_selected(self):
        todo = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.Checked]
        if not todo:
            return self.accept()
        self.next.setEnabled(False)
        device = self.cfg.settings['client_name']
        relay = self.relay

        def work():
            out = []
            for host in todo:
                try:
                    ep, info = net.relay_add_host(relay['url'], relay['token'], host, device)
                    out.append((host, ep, info, None))
                except net.HostError as e:
                    out.append((host, None, None, e.message))
            return out

        def done(res, err):
            self.next.setEnabled(True)
            if err:
                return self.say(str(err), True)
            errors = []
            for host, ep, info, e in res:
                if e:
                    errors.append('%s: %s' % (host['name'], e))
                    continue
                self.added.append(self.cfg.add_host(host['name'], ep, host.get('os_id') or info.get('os_id') or 'linux'))
            if errors:
                return self.say('<br>'.join(errors), True)
            self.accept()
        self.say('Pairing %d host(s)…' % len(todo))
        tasks.run(work, done, self)
