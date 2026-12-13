"""Hosting this computer, from the app: turn it on or off, make pairing codes, see paired devices.

The host agent runs as the mcd-host system service (root, so devices can act as the account
they pick). The app turns it on and off with systemctl and talks to it over its local socket."""
import socket

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget,
                               QCheckBox)

from . import tasks

try:
    from mcd_host import control, service
except ImportError:  # client installed without the host part
    control = service = None


def local_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('192.0.2.1', 9))  # no packet is sent; just picks the outgoing address
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return ips


def hosting_state():
    """{'installed', 'active', 'enabled', ...} plus agent 'info' when it answers."""
    if not service:
        return {'installed': False, 'active': False, 'enabled': False}
    st = service.status()
    if st.get('active'):
        try:
            st['info'] = control.call('status', timeout=3)
        except Exception as e:  # noqa: BLE001
            st['info_error'] = str(e)
    return st


class HostingPanel(QWidget):
    changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(12)
        self.title = QLabel()
        self.title.setStyleSheet('font-size: 15px; font-weight: 600;')
        v.addWidget(self.title)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.detail)
        row = QHBoxLayout()
        self.toggle = QCheckBox('Host this computer')
        self.toggle.clicked.connect(self._toggle)
        row.addWidget(self.toggle)
        row.addStretch(1)
        self.b_code = QPushButton('Make a pairing code…')
        self.b_code.clicked.connect(self.make_code)
        row.addWidget(self.b_code)
        v.addLayout(row)
        v.addWidget(QLabel('<b>Devices that can open this computer</b>'))
        from .apps.common import Table
        self.devices = Table(['Device', 'May act as', 'Last seen'], stretch=0)
        v.addWidget(self.devices, 1)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        self.b_remove = QPushButton('Remove device')
        self.b_remove.clicked.connect(self.remove_device)
        row2.addWidget(self.b_remove)
        v.addLayout(row2)
        self.state = {}
        self.refresh()
        self._timer = QTimer(self, interval=15000, timeout=self.refresh)
        self._timer.start()

    def refresh(self):
        tasks.run(hosting_state, self._got, self)

    def _got(self, st, err):
        st = st or {}
        self.state = st
        on, inst = bool(st.get('active')), bool(st.get('installed'))
        self.toggle.blockSignals(True)
        self.toggle.setChecked(on)
        self.toggle.setEnabled(inst)
        self.toggle.blockSignals(False)
        self.b_code.setEnabled(on)
        self.b_remove.setEnabled(on)
        if not inst:
            self.title.setText('Hosting is not installed')
            self.detail.setText('Install it with <code>sudo ./install.sh</code> from the mcd folder, then other computers '
                                'can open this one as a desktop.')
        elif on:
            info = st.get('info') or {}
            port = (info.get('listen') or ':7420').rpartition(':')[2]
            addrs = ', '.join('%s:%s' % (ip, port) for ip in local_ips()) or ('port ' + port)
            self.title.setText('Hosting is on')
            self.detail.setText(
                'Other computers can open this one at <b>%s</b> after pairing. Nothing is streamed: they draw their own '
                'desktop from data this computer describes.<br>Certificate fingerprint: <code>%s</code>'
                % (addrs, info.get('fingerprint', st.get('info_error', '…'))))
        else:
            self.title.setText('Hosting is off')
            self.detail.setText('No other computer can open this one. Paired devices are kept for when you turn it back on.')
        self._load_devices()
        self.changed.emit(on)

    def _load_devices(self):
        self.devices.setRowCount(0)
        if not self.state.get('active'):
            return

        def got(res, err):
            if err:
                return
            import time
            self.devices.setSortingEnabled(False)
            self.devices.setRowCount(0)
            for c in res.get('clients', []):
                r = self.devices.rowCount()
                self.devices.insertRow(r)
                it = QTableWidgetItem(c['name'])
                it.setData(Qt.UserRole, c['id'])
                self.devices.setItem(r, 0, it)
                self.devices.setItem(r, 1, QTableWidgetItem((c.get('accounts') or '*').replace('*', 'any account')))
                seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c.get('last_seen') else 'never'
                self.devices.setItem(r, 2, QTableWidgetItem(seen))
            self.devices.setSortingEnabled(True)
        tasks.run(lambda: control.call('clients'), got, self)

    def _toggle(self, on):
        self.toggle.setEnabled(False)
        self.title.setText('Turning hosting %s…' % ('on' if on else 'off'))
        set_hosting(on, self, self.refresh)

    def make_code(self):
        def got(r, err):
            if err:
                QMessageBox.warning(self, 'Pairing code', str(err))
                return
            port = r['listen'].rpartition(':')[2]
            addrs = '<br>'.join('<b>%s:%s</b>' % (ip, port) for ip in local_ips()) or 'port ' + port
            QMessageBox.information(
                self, 'Pairing code',
                '<p style="font-size:22px; letter-spacing:3px"><b>%s %s</b></p>'
                '<p>Valid %d minutes, one use. On the other computer choose <i>Add Host → Directly with a pairing '
                'code</i> and enter:</p><p>%s</p><p>It may act as: %s</p><p>It must show this fingerprint:<br>'
                '<code>%s</code></p>' % (r['code'][:3], r['code'][3:], r['minutes'], addrs,
                                         r['accounts'].replace('*', 'any account'), r['fingerprint']))
        tasks.run(lambda: control.call('pair'), got, self)

    def remove_device(self):
        row = self.devices.currentRow()
        if row < 0:
            return
        it = self.devices.item(row, 0)
        if QMessageBox.question(self, 'Remove device', 'Remove %s? It can no longer open this computer.' % it.text()) \
                != QMessageBox.Yes:
            return
        tasks.run(lambda: control.call('revoke', id=it.data(Qt.UserRole)), lambda r, e: self._load_devices(), self)


def set_hosting(on, parent, done=None):
    def fin(res, err):
        ok, msg = res if res else (False, str(err))
        if not ok:
            QMessageBox.warning(parent, 'Hosting', 'Could not turn hosting %s:\n%s' % ('on' if on else 'off', msg))
        if done:
            done()
    tasks.run(lambda: service.set_hosting(on), fin, parent)
