"""Client entry point: tray icon, host list, pairing, and one drawn desktop window per open host."""
import argparse
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog='mcd-client', description='Mirror Clone Desktop client')
    ap.add_argument('--background', action='store_true', help='start in the system tray')
    ap.add_argument('--open', metavar='HOST', help='open the desktop of this saved host (name)')
    a = ap.parse_args(argv)

    from .config import Config
    cfg = Config()
    scale = float(cfg.settings.get('scale', 1.0) or 1.0)
    if scale != 1.0 and 'QT_SCALE_FACTOR' not in os.environ:
        os.environ['QT_SCALE_FACTOR'] = str(scale)

    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    app.setApplicationName('mcd-client')
    app.setApplicationDisplayName('Mirror Clone Desktop')
    app.setDesktopFileName('mcd-client')
    from . import osdeps
    osdeps.setup_app(app)
    from .manager import Controller
    ctl = Controller(app, cfg)
    if not ctl.claim_instance(a.open):
        return 0
    ctl.start(background=a.background or cfg.settings.get('start_hidden'), open_name=a.open)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
