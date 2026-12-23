"""Users & Groups: the host's login accounts, like a desktop's Users settings.
Add accounts, set passwords, administrator (sudo/wheel) and Docker access, lock or delete.
Changing other accounts needs an administrator account (switch account in the top bar)."""
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from ..wm import AppWindow
from .common import Item, Table, button, row, tool


class AccountDialog(QDialog):
    def __init__(self, parent, title, name=None, ask_admin=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        f = QFormLayout(self)
        self.name = QLineEdit(name or '')
        self.name.setReadOnly(bool(name))
        self.full = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        self.admin = QCheckBox('Administrator (may use sudo)')
        f.addRow('User name', self.name)
        if not name:
            f.addRow('Full name', self.full)
        f.addRow('Password', self.pw)
        f.addRow('Again', self.pw2)
        if ask_admin and not name:
            f.addRow('', self.admin)
        self.msg = QLabel()
        self.msg.setStyleSheet('color: #c01c28;')
        f.addRow(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _ok(self):
        if not self.name.text().strip():
            return self.msg.setText('Enter a user name.')
        if len(self.pw.text()) < 6:
            return self.msg.setText('Use at least 6 characters.')
        if self.pw.text() != self.pw2.text():
            return self.msg.setText('The passwords do not match.')
        self.accept()


class UsersApp(AppWindow):
    app_id = 'users'
    needs = 'users'
    title = 'Users & Groups'
    keywords = ('user', 'account', 'root', 'sudo', 'password', 'group', 'admin')
    single = True
    default_size = (900, 560)

    def __init__(self, desk):
        super().__init__(desk)
        self.header.add_start(tool('↻', self.refresh, 'Refresh'))
        self.header.add_start(tool('+', self.add, 'Add account'))
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.note = QLabel()
        self.note.setObjectName('Muted')
        self.note.setWordWrap(True)
        lay.addWidget(row(self.note))
        self.t = Table(['Account', 'Full name', 'Type', 'Groups', 'Home', 'State'], stretch=3)
        self.t.setColumnWidth(0, 130)
        self.t.setColumnWidth(1, 150)
        self.t.setColumnWidth(2, 120)
        self.t.itemSelectionChanged.connect(self.sel_changed)
        lay.addWidget(self.t, 1)
        self.b_pw = button('Set password…', self.set_password)
        self.b_admin = button('Administrator', lambda: self.toggle('admin'))
        self.b_docker = button('Docker access', lambda: self.toggle('docker'))
        self.b_lock = button('Lock', lambda: self.toggle('locked'))
        self.b_switch = button('Act as this account', self.switch)
        self.b_del = button('Delete…', self.delete, kind='destructive')
        lay.addWidget(row(self.b_pw, self.b_admin, self.b_docker, self.b_lock, None, self.b_switch, self.b_del))
        self.data = {}
        self.sel_changed()
        self.refresh()

    def refresh(self):
        def got(res, err):
            if err:
                return self.note.setText(getattr(err, 'message', str(err)))
            self.data = res
            rows = []
            for a in res['accounts']:
                typ = 'Root' if a['uid'] == 0 else ('Administrator' if a['admin'] else 'Standard')
                state = ('Password login off' if a['uid'] == 0 else 'Locked') if a['locked'] else ''
                if a['name'] == res['you']:
                    state = ('You · ' + state) if state else 'You (acting as)'
                rows.append((a, [Item(a['name']), Item(a['full_name']), Item(typ, color='#c01c28' if a['uid'] == 0 else None),
                                 Item(', '.join(g for g in a['groups'] if g != a['name'])), Item(a['home']),
                                 Item(state, color='#c01c28' if a['locked'] and a['uid'] else None)]))
            self.t.fill(rows, keep_key=lambda d: d['name'])
            self.note.setText('Acting as <b>%s</b>. %s' % (
                res['you'], 'You can change any account.' if res['admin'] else
                'You can change your own password. To manage other accounts, switch to an administrator in the top bar.'))
            self.sel_changed()
        self.session.get('/api/users', got, owner=self)

    def sel_changed(self):
        a = self.t.current_data()
        admin = bool(self.data.get('admin'))
        me = bool(a and a['name'] == self.data.get('you'))
        self.b_pw.setEnabled(bool(a) and (admin or me))
        for b in (self.b_admin, self.b_docker, self.b_lock, self.b_del):
            b.setEnabled(bool(a) and admin and a['uid'] != 0)
        allowed = ((self.session.last_info or {}).get('account') or {}).get('allowed') or []
        self.b_switch.setEnabled(bool(a) and not me and a['name'] in allowed)
        if a:
            self.b_admin.setText('Remove administrator' if a['admin'] else 'Make administrator')
            self.b_docker.setText('Remove Docker access' if a['docker'] else 'Allow Docker')
            self.b_lock.setText('Unlock' if a['locked'] else 'Lock')
        self.b_del.setEnabled(self.b_del.isEnabled() and not me)

    def _post(self, path, body, done_msg=None):
        self.note.setText('Working…')
        self.session.post(path, body, lambda r, e: (self.error(e) if e else None, self.refresh()), self)

    def add(self):
        d = AccountDialog(self, 'Add account')
        if d.exec():
            self._post('/api/users/add', {'name': d.name.text().strip(), 'full_name': d.full.text().strip(),
                                          'password': d.pw.text(), 'admin': d.admin.isChecked()})

    def set_password(self):
        a = self.t.current_data()
        if not a:
            return
        d = AccountDialog(self, 'Password for %s' % a['name'], name=a['name'])
        if d.exec():
            self._post('/api/users/password', {'name': a['name'], 'password': d.pw.text()})

    def toggle(self, what):
        a = self.t.current_data()
        if not a:
            return
        new = not a[what]
        if what == 'admin' and new and not self.confirm('Make administrator', '%s will be able to run anything as root with sudo.' % a['name'], 'Make administrator'):
            return
        self._post('/api/users/set', {'name': a['name'], what: new})

    def delete(self):
        a = self.t.current_data()
        if not a:
            return
        box = QDialog(self)
        box.setWindowTitle('Delete %s' % a['name'])
        v = QVBoxLayout(box)
        v.addWidget(QLabel('Delete the account <b>%s</b>? It can no longer log in.' % a['name']))
        home = QCheckBox('Also delete its home folder %s' % a['home'])
        v.addWidget(home)
        bb = QDialogButtonBox()
        bb.addButton('Delete', QDialogButtonBox.DestructiveRole).clicked.connect(box.accept)
        bb.addButton(QDialogButtonBox.Cancel).clicked.connect(box.reject)
        v.addWidget(bb)
        if box.exec():
            self._post('/api/users/delete', {'name': a['name'], 'remove_home': home.isChecked()})

    def switch(self):
        a = self.t.current_data()
        if a:
            self.desk.switch_account(a['name'])
