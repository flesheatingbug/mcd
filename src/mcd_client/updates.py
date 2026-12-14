"""Updates in the app (Linux). The update itself is installed by root: through the hosting agent
when it runs, otherwise with pkexec. See docs/UPDATES.md."""
import os
import shutil
import subprocess
import sys

from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from . import __version__, tasks

try:
    from mcd_host import control, update
except ImportError:  # pragma: no cover
    control = update = None

MCD = os.environ.get('MCD_CLIENT_EXEC') or shutil.which('mcd') or '/usr/local/bin/mcd'


def supported():
    """Installs made with install.sh (root updates /opt/mcd). The AppImage updates itself (winupdate.py)."""
    return update is not None and sys.platform.startswith('linux') and not os.environ.get('MCD_APPDIR')


def _root(*args):
    """Run `mcd <args>` as root via the agent's socket or pkexec. Returns a message."""
    r = subprocess.run(['pkexec', MCD, *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip() or 'Not authorised.')
    return r.stdout.strip()


def install_now():
    try:
        return control.call('update_apply', timeout=180).get('message', '')
    except Exception:  # noqa: BLE001 - hosting off or not allowed: ask for the password
        return _root('update')


def set_auto(on):
    try:
        control.call('update_auto', on=on)
    except Exception:  # noqa: BLE001
        _root('update', '--auto', 'on' if on else 'off')


def restart_needed():
    return supported() and update.newer(update.installed_version(), __version__)


def restart_app():
    subprocess.Popen(['sh', '-c', 'sleep 1; exec "$0" --background', MCD], start_new_session=True)


class UpdatesRow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.state = QLabel('Version %s' % __version__)
        self.state.setWordWrap(True)
        self.b_check = QPushButton('Check now')
        self.b_check.clicked.connect(self.check)
        self.b_install = QPushButton('Install')
        self.b_install.clicked.connect(self.install)
        self.b_install.hide()
        h.addWidget(self.state, 1)
        h.addWidget(self.b_check)
        h.addWidget(self.b_install)
        self.auto = QCheckBox('Install updates automatically')
        self.auto.setChecked(update.auto_enabled())
        self.auto.clicked.connect(self.toggle_auto)
        self.check()

    def check(self):
        self.state.setText('Version %s · checking…' % __version__)
        tasks.run(update.check, self._got, self)

    def _got(self, st, err):
        if err or not st:
            return self.state.setText('Version %s · could not check (%s)' % (__version__, err))
        self.auto.setChecked(st['auto'])
        if restart_needed():
            self.state.setText('Version %s is installed. Restart the app to use it.' % st['installed'])
            self.b_install.setText('Restart app')
            self.b_install.show()
        elif st['error']:
            self.state.setText('Version %s · could not check: %s' % (__version__, st['error']))
        elif st['available']:
            self.state.setText('Version %s · <b>%s is available</b>' % (__version__, st['latest']))
            self.b_install.setText('Install %s' % st['latest'])
            self.b_install.show()
        else:
            self.state.setText('Version %s · up to date' % __version__)
            self.b_install.hide()

    def install(self):
        if restart_needed():
            restart_app()
            from PySide6.QtWidgets import QApplication
            QApplication.quit()
            return
        self.b_install.setEnabled(False)
        self.state.setText('Installing…')

        def done(msg, err):
            self.b_install.setEnabled(True)
            if err:
                QMessageBox.warning(self, 'Update', str(getattr(err, 'message', err)))
                return self.check()
            self.state.setText(msg or 'Installing. This takes a minute; then restart the app.')
        tasks.run(install_now, done, self)

    def toggle_auto(self, on):
        def done(_r, err):
            if err:
                QMessageBox.warning(self, 'Automatic updates', str(getattr(err, 'message', err)))
            self.auto.setChecked(update.auto_enabled())
        tasks.run(lambda: set_auto(on), done, self)
