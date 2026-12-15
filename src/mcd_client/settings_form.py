"""This client's settings (shared by the tray window and each drawn desktop's Settings app)."""
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QWidget

from . import lock as lockmod
from .osdeps import autostart_enabled, set_autostart  # noqa: F401 (also used by other modules)


RES_LABELS = [('window', 'Follow the window'), ('fullscreen', 'Full screen'), ('1280x720', '1280 × 720'),
              ('1366x768', '1366 × 768'), ('1600x900', '1600 × 900'), ('1920x1080', '1920 × 1080'), ('2560x1440', '2560 × 1440')]


class ClientSettingsForm(QWidget):
    def __init__(self, cfg, desk=None):
        super().__init__()
        self.cfg = cfg
        s = cfg.settings
        f = QFormLayout(self)
        f.setContentsMargins(24, 18, 24, 18)
        f.setVerticalSpacing(12)
        self.res = QComboBox()
        for k, label in RES_LABELS:
            self.res.addItem(label, k)
        self.res.setCurrentIndex(max(0, [k for k, _ in RES_LABELS].index(s['resolution']) if s['resolution'] in dict(RES_LABELS) else 0))
        self.res.currentIndexChanged.connect(self.save)
        f.addRow('Desktop size', self.res)
        self.scale = QComboBox()
        for v in (1.0, 1.25, 1.5, 1.75, 2.0):
            self.scale.addItem('%d%%' % int(v * 100), v)
        self.scale.setCurrentIndex(max(0, self.scale.findData(float(s.get('scale', 1.0)))))
        self.scale.currentIndexChanged.connect(self.save)
        f.addRow('Scale', self.scale)
        f.addRow('', QLabel('<small>Scale applies the next time the client starts. A desktop can also pick its own size '
                            'from the menu at the top right.</small>'))
        self.sync = QSpinBox()
        self.sync.setRange(5, 3600)
        self.sync.setSuffix(' seconds')
        self.sync.setValue(int(s.get('sync_seconds', 30)))
        self.sync.valueChanged.connect(self.save)
        f.addRow('Sync every', self.sync)
        self.bg = QCheckBox('Keep running in the system tray when windows are closed')
        self.bg.setChecked(bool(s.get('background', True)))
        self.bg.toggled.connect(self.save)
        f.addRow('Background', self.bg)
        self.auto = QCheckBox('Start in the tray when I log in')
        self.auto.setChecked(autostart_enabled())
        self.auto.toggled.connect(set_autostart)
        f.addRow('Autostart', self.auto)
        row = QHBoxLayout()
        self.pw_state = QLabel()
        self.pw_set = QPushButton()
        self.pw_set.clicked.connect(self.set_password)
        self.pw_off = QPushButton('Remove')
        self.pw_off.clicked.connect(self.remove_password)
        row.addWidget(self.pw_state)
        row.addStretch(1)
        row.addWidget(self.pw_set)
        row.addWidget(self.pw_off)
        f.addRow('Password', row)
        self.idle = QComboBox()
        for m, label in ((0, 'Only when it starts'), (5, 'After 5 idle minutes'), (15, 'After 15 idle minutes'),
                         (30, 'After 30 idle minutes'), (60, 'After 1 idle hour')):
            self.idle.addItem(label, m)
        self.idle.setCurrentIndex(max(0, self.idle.findData(int(s.get('lock_minutes') or 0))))
        self.idle.currentIndexChanged.connect(self.save)
        f.addRow('Ask for it', self.idle)
        self._pw_ui()
        from . import updates, winupdate
        if updates.supported():
            self.updates = updates.UpdatesRow()
            f.addRow('Updates', self.updates)
            f.addRow('', self.updates.auto)
        elif winupdate.instance:
            self.updates = winupdate.UpdatesRow(winupdate.instance)
            f.addRow('Updates', self.updates)
            f.addRow('', self.updates.auto)
        from . import appimage
        if appimage.active():
            row = QHBoxLayout()
            self.menu_state = QLabel()
            self.menu_state.setWordWrap(True)
            self.menu_btn = QPushButton('Add to app menu')
            self.menu_btn.clicked.connect(self.integrate)
            row.addWidget(self.menu_state, 1)
            row.addWidget(self.menu_btn)
            f.addRow('App menu', row)
            self._menu_ui()

    def _menu_ui(self):
        from . import appimage
        on = appimage.integrated()
        self.menu_state.setText(('In the app menu, from %s' if on else 'Running from %s') % appimage.APPIMAGE)
        self.menu_btn.setText('Update entry' if on else 'Add to app menu')

    def integrate(self):
        from . import appimage
        try:
            path = appimage.integrate()
        except OSError as e:
            return QMessageBox.warning(self, 'App menu', str(e))
        self._menu_ui()
        QMessageBox.information(self, 'App menu', 'Mirror Clone Desktop is in your app menu. The app lives in %s and '
                                'updates itself there.' % path)

    def _pw_ui(self):
        on = bool(self.cfg.settings.get('lock'))
        self.pw_state.setText('On: needed to open the client' if on else 'Off: anyone at this computer can open your hosts')
        self.pw_set.setText('Change…' if on else 'Set a password…')
        self.pw_off.setVisible(on)
        self.idle.setEnabled(on)

    def set_password(self):
        d = lockmod.SetPasswordDialog(self.cfg.settings.get('lock'), self)
        if d.exec() and d.result_lock:
            self.cfg.settings['lock'] = d.result_lock
            self.cfg.save()
            self._pw_ui()

    def remove_password(self):
        d = lockmod.UnlockDialog(self.cfg.settings['lock'], self)
        d.setWindowTitle('Remove the client password')
        if d.exec():
            self.cfg.settings['lock'] = None
            self.cfg.save()
            self._pw_ui()
            QMessageBox.information(self, 'Password removed', 'The client no longer asks for a password.')

    def save(self):
        s = self.cfg.settings
        s['resolution'] = self.res.currentData()
        s['scale'] = self.scale.currentData()
        s['sync_seconds'] = self.sync.value()
        s['background'] = self.bg.isChecked()
        if hasattr(self, 'idle'):
            s['lock_minutes'] = self.idle.currentData()
        self.cfg.save()
