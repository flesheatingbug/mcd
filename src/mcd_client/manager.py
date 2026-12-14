"""Tray icon, host list and pairing (drawn with the client's own native look)."""
import os
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from . import __version__, lock, net, osdeps, tasks, theme
from .relaydialog import RelayDialog
from .settings_form import ClientSettingsForm


def app_icon():
    if QIcon.hasThemeIcon('mcd-client'):
        return QIcon.fromTheme('mcd-client')
    return QIcon(os.path.join(os.path.dirname(__file__), 'mcd-client.svg'))


class PairDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle('Add a host')
        self.setMinimumWidth(520)
        self.result_host = None
        self.fp = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel('On the host, run <b>mcd host pair</b>. It shows a one-time code and the '
                             'certificate fingerprint to compare.'))
        lay.itemAt(0).widget().setWordWrap(True)
        f = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText('e.g. Home server (filled in from the host)')
        self.address = QLineEdit()
        self.address.setPlaceholderText('192.168.1.20:7420 (the host as seen from here, or from the relay)')
        self.use_relay = QCheckBox('Connect through an mcd relay')
        self.relay_url = QLineEdit()
        self.relay_url.setPlaceholderText('https://mcd.example.com')
        self.relay_key = QLineEdit()
        self.relay_key.setEchoMode(QLineEdit.Password)
        self.relay_key.setPlaceholderText('relay access key')
        self.code = QLineEdit()
        self.code.setPlaceholderText('123 456')
        f.addRow('Host address', self.address)
        f.addRow('', self.use_relay)
        f.addRow('Relay', self.relay_url)
        f.addRow('Relay key', self.relay_key)
        f.addRow('Pairing code', self.code)
        f.addRow('Name', self.name)
        lay.addLayout(f)
        self.fp_label = QLabel()
        self.fp_label.setWordWrap(True)
        self.fp_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.fp_label)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = self.buttons.addButton('Connect', QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.step)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.use_relay.toggled.connect(self._relay_toggled)
        self._relay_toggled(False)

    def _relay_toggled(self, on):
        self.relay_url.setEnabled(on)
        self.relay_key.setEnabled(on)

    def _relay(self):
        if not self.use_relay.isChecked():
            return None
        return {'url': self.relay_url.text().strip().rstrip('/'), 'key': self.relay_key.text().strip()}

    def _addr(self):
        a = self.address.text().strip()
        return a if ':' in a.rsplit(']', 1)[-1] else a + ':7420'

    def step(self):
        self.go.setEnabled(False)
        if self.fp is None:
            self.fp_label.setText('Connecting…')

            def got(res, err):
                self.go.setEnabled(True)
                if err:
                    self.fp_label.setText('<span style="color:#c01c28">%s</span>' % getattr(err, 'message', err))
                    return
                self.fp, hello = res
                if not self.name.text().strip():
                    self.name.setText(hello.get('hostname', ''))
                self.os_id = hello.get('os_id', 'linux')
                self.fp_label.setText('Found <b>%s</b> (%s).<br>Check that the host shows this fingerprint:<br><tt>%s</tt>'
                                      % (hello.get('hostname'), hello.get('os'), self.fp))
                self.go.setText('Fingerprint matches, pair')
                for w in (self.address, self.use_relay, self.relay_url, self.relay_key):
                    w.setEnabled(False)
            tasks.run(lambda: net.probe(self._addr(), self._relay()), got, self)
            return

        def paired(ep, err):
            self.go.setEnabled(True)
            if err:
                self.fp_label.setText(self.fp_label.text() + '<br><span style="color:#c01c28">%s</span>' % getattr(err, 'message', err))
                return
            self.result_host = self.cfg.add_host(self.name.text().strip() or 'Host', ep, self.os_id)
            self.accept()
        code = self.code.text().replace(' ', '').strip()
        tasks.run(lambda: net.pair(self._addr(), self.fp, code, self.cfg.settings['client_name'], self._relay()), paired, self)


class HostsWindow(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle('Mirror Clone Desktop')
        self.setWindowIcon(app_icon())
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        title = QLabel('<span style="font-size:15pt;font-weight:600">Hosts</span><br>'
                       '<span style="color:gray">Open a host to get its desktop, drawn here from its data.</span>')
        lay.addWidget(title)
        self.list = QListWidget()
        self.list.setIconSize(QSize(40, 40))
        self.list.itemActivated.connect(lambda it: ctl.open_host(it.data(Qt.UserRole)))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        b_add = QPushButton('Add Host…')
        add_menu = QMenu(b_add)
        add_menu.addAction('From a relay (sign in)…', self.add_relay)
        add_menu.addAction('Directly with a pairing code…', self.add)
        add_menu.addAction('Paste an mcd:// link (from a QR code)…', self.add_link)
        b_add.setMenu(add_menu)
        b_open = QPushButton('Open')
        b_open.clicked.connect(lambda: self._sel(ctl.open_host))
        b_rm = QPushButton('Remove')
        b_rm.clicked.connect(lambda: self._sel(self.remove))
        b_set = QPushButton('Settings')
        b_set.clicked.connect(ctl.show_settings)
        for b in (b_add, b_rm, b_set):
            row.addWidget(b)
        row.addStretch(1)
        b_open.setDefault(True)
        row.addWidget(b_open)
        lay.addLayout(row)
        self.refresh()

    def _sel(self, fn):
        it = self.list.currentItem()
        if it:
            fn(it.data(Qt.UserRole))

    def refresh(self):
        self.list.clear()
        for h in self.ctl.cfg.hosts:
            look = theme.look_for(h.get('os_id'))
            where = ('via relay %s' % h['relay']['url']) if h.get('relay') else h['address']
            open_ = ' · open' if h['id'] in self.ctl.desks else ''
            it = QListWidgetItem(theme.icon('computer'), '%s\n%s · %s%s' % (h['name'], look['label'], where, open_))
            it.setData(Qt.UserRole, h['id'])
            self.list.addItem(it)
        if not self.ctl.cfg.hosts:
            it = QListWidgetItem('No hosts yet. Click "Add Host…" to pair one.')
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)

    def add(self):
        d = PairDialog(self.ctl.cfg, self)
        if d.exec() == QDialog.Accepted and d.result_host:
            self.refresh()
            self.ctl.rebuild_tray()
            self.ctl.open_host(d.result_host['id'])

    def add_link(self):
        from .linkdialog import LinkDialog
        d = LinkDialog(self.ctl.cfg, self)
        if d.exec() != QDialog.Accepted:
            return
        if d.added:
            self.refresh()
            self.ctl.rebuild_tray()
            self.ctl.open_host(d.added[0]['id'])
        elif d.joined:   # signed in to a relay: pick its hosts, as after signing in
            self.add_relay(d.joined)

    def add_relay(self, relay=None):
        d = RelayDialog(self.ctl.cfg, self)
        if relay:
            d.use_known(relay)
        if d.exec() == QDialog.Accepted and d.added:
            self.refresh()
            self.ctl.rebuild_tray()
            if len(d.added) == 1:
                self.ctl.open_host(d.added[0]['id'])

    def remove(self, hid):
        h = self.ctl.cfg.host(hid)
        if h and QMessageBox.question(self, 'Remove host', 'Forget %s on this computer? (To also remove this computer '
                                      'from the host, use Settings → Paired Devices on its desktop first.)' % h['name']) == QMessageBox.Yes:
            if hid in self.ctl.desks:
                self.ctl.desks[hid].close()
            self.ctl.cfg.remove_host(hid)
            self.refresh()
            self.ctl.rebuild_tray()

    def closeEvent(self, e):
        if self.ctl.keep_running():
            e.ignore()
            self.hide()
            self.ctl.hint_tray()
        else:
            e.accept()


class Controller:
    def __init__(self, app, cfg):
        self.app = app
        self.cfg = cfg
        self.desks = {}
        self.sessions = {}
        self.tray = None
        self.win = None
        self.settings_win = None
        self._hinted = False
        self.server = None
        self.locked = False
        self.hidden_on_lock = []
        self.idle = lock.IdleWatch()
        app.installEventFilter(self.idle)
        self.idle_timer = QTimer()
        self.idle_timer.timeout.connect(self._check_idle)
        self.idle_timer.start(20000)

    # ---------------------------------------------------------------- client password
    def _check_idle(self):
        mins = int(self.cfg.settings.get('lock_minutes') or 0)
        if self.cfg.settings.get('lock') and mins and not self.locked and time.time() - self.idle.last > mins * 60:
            self.lock_now()

    def lock_now(self):
        if not self.cfg.settings.get('lock') or self.locked:
            return
        self.locked = True
        self.hidden_on_lock = [w for w in list(self.desks.values()) + [self.win, self.settings_win] if w and w.isVisible()]
        for w in self.hidden_on_lock:
            w.hide()
        if self.tray:
            self.tray.showMessage('Locked', 'Mirror Clone Desktop locked itself. Click the tray icon to unlock.', app_icon(), 4000)
        self.rebuild_tray()

    def unlocked(self):
        """True when the client may be used now (asks for the password if needed)."""
        lk = self.cfg.settings.get('lock')
        if not lk or (not self.locked and self._started):
            return True
        d = lock.UnlockDialog(lk)
        if not d.exec():
            return False
        self.locked = False
        self.idle.last = time.time()
        for w in self.hidden_on_lock:
            w.show()
        self.hidden_on_lock = []
        self.rebuild_tray()
        return True

    # single instance: a second launch just shows the running one
    def claim_instance(self, open_name):
        name = 'mcd-client-%s' % osdeps.user_key()
        s = QLocalSocket()
        s.connectToServer(name)
        if s.waitForConnected(300):
            s.write(('open:%s' % (open_name or '')).encode())
            s.waitForBytesWritten(500)
            s.disconnectFromServer()
            return False
        QLocalServer.removeServer(name)
        self.server = QLocalServer()
        self.server.newConnection.connect(self._other_instance)
        self.server.listen(name)
        return True

    def _other_instance(self):
        c = self.server.nextPendingConnection()

        def read():
            msg = bytes(c.readAll()).decode()
            name = msg.split(':', 1)[1] if msg.startswith('open:') else ''
            h = next((x for x in self.cfg.hosts if x['name'] == name), None) if name else None
            self.open_host(h['id']) if h else self.show_hosts()
        c.readyRead.connect(read)

    def keep_running(self):
        return bool(self.cfg.settings.get('background', True)) and self.tray is not None and QSystemTrayIcon.isSystemTrayAvailable()

    _started = False

    def start(self, background=False, open_name=None):
        self.app.setQuitOnLastWindowClosed(False)
        self._upd_timer = QTimer(self.app, interval=10 * 60 * 1000, timeout=self._check_updated)
        self._upd_timer.start()
        from . import winupdate
        if winupdate.supported() and not winupdate.instance:
            winupdate.instance = winupdate.Updater(self.cfg, self.quit, self.app)
            winupdate.instance.changed.connect(self._win_update_changed)
            winupdate.instance.start()
        if self.cfg.settings.get('lock'):
            if background:
                self.locked = True  # tray only; asks when you open something
            elif not self.unlocked():
                QTimer.singleShot(0, self.app.quit)
                return
        self._started = True
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon())
            self.tray.setToolTip('Mirror Clone Desktop')
            self.tray.activated.connect(lambda r: self.show_hosts() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
            self.rebuild_tray()
            self.tray.show()
        self.win = HostsWindow(self)
        if open_name:
            h = next((x for x in self.cfg.hosts if x['name'] == open_name), None)
            if h:
                self.open_host(h['id'])
                return
        if not background or not self.tray:
            self.show_hosts()
        QTimer.singleShot(1500, self._offer_app_menu)

    def _offer_app_menu(self):
        """First start of the AppImage: offer to install it (~/Applications plus an app menu entry)."""
        from . import appimage
        if not appimage.active() or appimage.integrated() or self.cfg.settings.get('appimage_asked') == appimage.APPIMAGE:
            return
        self.cfg.settings['appimage_asked'] = appimage.APPIMAGE
        self.cfg.save()
        r = QMessageBox.question(self.win, 'Install Mirror Clone Desktop',
                                 'Add Mirror Clone Desktop to your app menu?\n\nThe app is copied to ~/Applications, where it '
                                 'updates itself from GitHub. You can do this later in Settings → This app.',
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes:
            try:
                appimage.integrate()
            except OSError as e:
                QMessageBox.warning(self.win, 'App menu', str(e))

    def rebuild_tray(self):
        if not self.tray:
            return
        m = QMenu()
        head = m.addAction('Mirror Clone Desktop %s' % __version__)
        head.setEnabled(False)
        m.addSeparator()
        for h in self.cfg.hosts:
            a = QAction(('● ' if h['id'] in self.desks else '') + h['name'], m)
            a.triggered.connect(lambda _=False, hid=h['id']: self.open_host(hid))
            m.addAction(a)
        if self.cfg.hosts:
            m.addSeparator()
        m.addAction('Hosts…', self.show_hosts)
        if osdeps.CAN_HOST:
            self._host_act = m.addAction('Host this computer')
            self._host_act.setCheckable(True)
            self._host_act.setEnabled(False)
            self._host_act.triggered.connect(self._tray_hosting)
            self._update_host_act()
        if self.cfg.settings.get('lock') and not self.locked:
            m.addAction('Lock now', self.lock_now)
        m.addAction('Settings…', self.show_settings)
        from . import updates
        if updates.restart_needed():
            m.addAction('Restart to finish updating', lambda: (updates.restart_app(), self.quit()))
        from . import winupdate
        wu = winupdate.instance
        if wu and wu.state in ('available', 'ready') and wu.info:
            m.addAction('Update to %s…' % wu.info['version'], lambda: winupdate.ask_restart(wu, self.quit))
        m.addSeparator()
        m.addAction('Quit', self.quit)
        self._tray_menu = m
        self.tray.setContextMenu(m)

    def _update_host_act(self):
        if not osdeps.CAN_HOST:
            return
        from .hosting import hosting_state
        act = self._host_act

        def got(st, err):
            try:
                st = st or {}
                act.setEnabled(bool(st.get('installed')))
                act.setChecked(bool(st.get('active')))
                act.setText('Host this computer' if st.get('installed') else 'Hosting not installed')
            except RuntimeError:  # menu was rebuilt meanwhile
                pass
        tasks.run(hosting_state, got)

    def _tray_hosting(self, on):
        from .hosting import set_hosting
        if not self.unlocked():
            self._update_host_act()
            return
        set_hosting(on, None, self._update_host_act)

    def hint_tray(self):
        if self.tray and not self._hinted:
            self._hinted = True
            self.tray.showMessage('Still running', 'Mirror Clone Desktop keeps running in the system tray.', app_icon(), 4000)

    def show_hosts(self):
        if not self.unlocked():
            return
        self.win.refresh()
        self.win.show()
        self.win.raise_()
        self.win.activateWindow()

    def show_settings(self):
        if not self.unlocked():
            return
        if not self.settings_win:
            from PySide6.QtWidgets import QTabWidget
            self.settings_win = QTabWidget()
            self.settings_win.addTab(ClientSettingsForm(self.cfg), 'This app')
            if osdeps.CAN_HOST:
                from .hosting import HostingPanel
                hp = HostingPanel()
                hp.changed.connect(lambda _on: self.tray and self._update_host_act())
                self.settings_win.addTab(hp, 'Hosting')
            self.settings_win.setWindowTitle('Mirror Clone Desktop settings')
            self.settings_win.setWindowIcon(app_icon())
            self.settings_win.resize(620, 460)
        self.settings_win.show()
        self.settings_win.raise_()

    def open_host(self, hid):
        from .desktop import DesktopWindow
        from .session import HostSession
        if not self.unlocked():
            return
        if hid in self.desks:
            d = self.desks[hid]
            d.showNormal() if d.isMinimized() else d.show()
            d.raise_()
            d.activateWindow()
            return
        h = self.cfg.host(hid)
        if not h:
            return
        s = HostSession(self.cfg, h)
        d = DesktopWindow(self.cfg, s)
        d.closed.connect(self._desk_closed)
        self.sessions[hid] = s
        self.desks[hid] = d
        s.start()
        if not d.isFullScreen():
            d.show()
        if self.win and self.win.isVisible():
            self.win.hide()
        self.rebuild_tray()

    def _desk_closed(self, hid):
        self.desks.pop(hid, None)
        s = self.sessions.pop(hid, None)
        if s:
            s.stop()
        self.rebuild_tray()
        if not self.desks and not self.keep_running():
            if not (self.win and self.win.isVisible()):
                self.show_hosts()
        elif not self.desks:
            self.hint_tray()

    def _win_update_changed(self):
        from . import winupdate
        wu = winupdate.instance
        if wu.state not in ('available', 'ready'):
            return
        self.rebuild_tray()
        key = (wu.state, wu.info['version'])
        if self.tray and getattr(self, '_told_win_update', None) != key and (wu.state == 'ready' or not wu.auto):
            self._told_win_update = key
            self.tray.showMessage('Update available',
                                  'Mirror Clone Desktop %s is %s. Click here, or use the tray menu, to restart and update.'
                                  % (wu.info['version'], 'ready to install' if wu.state == 'ready' else 'available'),
                                  app_icon(), 10000)
            try:
                self.tray.messageClicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.tray.messageClicked.connect(lambda: winupdate.ask_restart(wu, self.quit))

    def _check_updated(self):
        from . import updates
        if updates.restart_needed() and not getattr(self, '_told_update', False):
            self._told_update = True
            self.rebuild_tray()
            if self.tray:
                self.tray.showMessage('Mirror Clone Desktop was updated',
                                      'Restart the app to use the new version (tray menu → Restart to finish updating).',
                                      app_icon(), 8000)

    def quit(self):
        for d in list(self.desks.values()):
            d.close()
        if self.tray:
            self.tray.hide()
        self.app.quit()
