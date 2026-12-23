"""Hosting this computer, from the app: turn it on or off, make pairing codes, see paired devices.

On Linux the host agent runs as the mcd-host system service (root, so devices can act as the account they
pick); the app turns it on and off with systemctl. On Windows it is a scheduled task that runs as the person
who turned it on (see mcd_host/win/service.py). Either way the app talks to it over its local socket."""
import socket

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import appimage, osdeps, tasks

try:
    from mcd_host import control
    from mcd_host.osapi import service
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
        self.b_code = QPushButton('Pair a device (QR code)…')
        self.b_code.clicked.connect(self.make_code)
        row.addWidget(self.b_code)
        self.b_install = QPushButton('Install hosting…')
        self.b_install.clicked.connect(self.install_hosting)
        self.b_install.hide()
        row.addWidget(self.b_install)
        v.addLayout(row)
        self.admin = QCheckBox('Allow administrator tasks from paired devices')
        self.admin.setToolTip('Lets paired devices start and stop services, end any process and install programs for everyone. '
                              'Windows asks you to approve this change.')
        self.admin.clicked.connect(self._set_admin)
        self.admin.setVisible(osdeps.WINDOWS)
        v.addWidget(self.admin)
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
        self.admin.setChecked(bool(st.get('admin')))
        self.admin.setEnabled(on)
        self.b_code.setEnabled(on)
        self.b_remove.setEnabled(on)
        self.b_install.setVisible(not inst and bool(service) and appimage.bundle_dir() is not None)
        if not inst:
            self.title.setText('Hosting is not installed')
            if self.b_install.isVisible():
                self.detail.setText('Hosting runs as a small system service (it needs your password once to install). '
                                    'Then other computers and phones can open this one as a desktop.')
            else:
                self.detail.setText('Install it with <code>sudo ./install.sh</code> from the mcd folder, then other computers '
                                    'can open this one as a desktop.')
        elif on:
            info = st.get('info') or {}
            port = (info.get('listen') or ':7420').rpartition(':')[2]
            addrs = ', '.join('%s:%s' % (ip, port) for ip in local_ips()) or ('port ' + port)
            self.title.setText('Hosting is on')
            when = ''
            if st.get('logon'):
                when = ('<br>It starts with the PC, also before you sign in.' if st['logon'] == 'S4U' else
                        '<br>Windows only lets it run while you are signed in on this PC.') + ' A sleeping PC cannot be reached.'
            self.detail.setText(
                'Other computers can open this one at <b>%s</b> after pairing. Nothing is streamed: they draw their own '
                'desktop from data this computer describes.%s<br>Certificate fingerprint: <code>%s</code>'
                % (addrs, when, info.get('fingerprint', st.get('info_error', '…'))))
        else:
            self.title.setText('Hosting is off')
            self.detail.setText('No other computer can open this one. ' + (
                'Turning it on asks for administrator approval once, for a background task and a firewall rule. Paired devices then '
                'use this PC as you.' if st.get('needs_prompt') else 'Paired devices are kept for when you turn it back on.'))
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

    def _set_admin(self, on):
        if on and QMessageBox.question(
                self, 'Administrator tasks', 'Paired devices, and programs running as you on this PC, will be able to change anything '
                'on it without Windows asking first. Allow this?') != QMessageBox.Yes:
            self.admin.setChecked(False)
            return
        self.admin.setEnabled(False)
        self.title.setText('Restarting hosting…')
        set_hosting(True, self, self.refresh, admin=on)

    def make_code(self):
        def got(r, err):
            if err:
                QMessageBox.warning(self, 'Pair a device', str(getattr(err, 'message', err)))
                return
            PairQrDialog(r, self).exec()
            self._load_devices()
        tasks.run(lambda: control.call('pair'), got, self)

    def install_hosting(self):
        self.b_install.setEnabled(False)
        self.title.setText('Installing hosting…')

        def done(msg, err):
            self.b_install.setEnabled(True)
            if err:
                QMessageBox.warning(self, 'Install hosting', str(getattr(err, 'message', err)))
            self.refresh()
        tasks.run(appimage.install_hosting, done, self)

    def remove_device(self):
        row = self.devices.currentRow()
        if row < 0:
            return
        it = self.devices.item(row, 0)
        if QMessageBox.question(self, 'Remove device', 'Remove %s? It can no longer open this computer.' % it.text()) \
                != QMessageBox.Yes:
            return
        tasks.run(lambda: control.call('revoke', id=it.data(Qt.UserRole)), lambda r, e: self._load_devices(), self)


class PairQrDialog(QDialog):
    """The pairing code as a QR code (an mcd://host link, the same one the Android app scans), waiting for the device."""

    def __init__(self, r, parent=None):
        super().__init__(parent)
        from mcd_host import links
        from .linkdialog import qr_block
        self.setWindowTitle('Pair a device with this computer')
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        addr = links.host_address(r['listen'])
        link = links.host_link(addr, r['fingerprint'], r['code'], r['host'])
        qr_block(link, v, 'Scan with the Android app (Scan QR code). On a computer: Add Host → Paste an mcd:// link.')
        info = QLabel('<p>Or type it in: address <b>%s</b>, code <b style="font-size:16pt; letter-spacing:2px">%s %s</b><br>'
                      'One use, %d minutes. It may act as: %s<br>Certificate fingerprint:<br><tt>%s</tt></p>'
                      % (addr, r['code'][:3], r['code'][3:], r['minutes'], r['accounts'].replace('*', 'any account'), r['fingerprint']))
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(info)
        self.status = QLabel('Waiting for the device…')
        self.status.setStyleSheet('color: gray')
        v.addWidget(self.status)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.before = None
        self.timer = QTimer(self, interval=2000, timeout=self._poll)
        self.timer.start()
        self._poll()

    def _poll(self):
        def got(res, err):
            if err or not res:
                return
            ids = {c['id']: c['name'] for c in res.get('clients', [])}
            if self.before is None:
                self.before = set(ids)
                return
            new = [n for i, n in ids.items() if i not in self.before]
            if new:
                self.timer.stop()
                self.status.setText('<b style="color:#26a269">Paired: %s</b>' % ', '.join(new))
        tasks.run(lambda: control.call('clients'), got, self)


def set_hosting(on, parent, done=None, **kw):
    def fin(res, err):
        ok, msg = res if res else (False, str(err))
        if not ok:
            QMessageBox.warning(parent, 'Hosting', 'Could not turn hosting %s:\n%s' % ('on' if on else 'off', msg))
        if done:
            done()
    tasks.run(lambda: service.set_hosting(on, **kw), fin, parent)
