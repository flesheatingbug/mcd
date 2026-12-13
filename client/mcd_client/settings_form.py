"""This client's settings (shared by the tray window and each drawn desktop's Settings app)."""
import os
import sys

from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QSpinBox, QWidget

AUTOSTART = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'autostart', 'mcd-client.desktop')


def autostart_enabled():
    return os.path.exists(AUTOSTART)


def set_autostart(on):
    if on:
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        exe = os.environ.get('MCD_CLIENT_EXEC') or ('%s -m mcd_client' % sys.executable)
        with open(AUTOSTART, 'w') as f:
            f.write('[Desktop Entry]\nType=Application\nName=Mirror Clone Desktop\nExec=%s --background\n'
                    'Icon=computer\nX-GNOME-Autostart-enabled=true\nX-KDE-autostart-after=panel\n' % exe)
    elif os.path.exists(AUTOSTART):
        os.unlink(AUTOSTART)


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

    def save(self):
        s = self.cfg.settings
        s['resolution'] = self.res.currentData()
        s['scale'] = self.scale.currentData()
        s['sync_seconds'] = self.sync.value()
        s['background'] = self.bg.isChecked()
        self.cfg.save()
