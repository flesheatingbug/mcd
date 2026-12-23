"""Smoke test for packaged builds (the AppImage in CI): import every module, draw the icon and a QR code,
report to a file, open no window. Run with MCD_SMOKE_TEST=<file>."""
import importlib
import os
import pkgutil
import traceback


def run(out):
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import mcd_client
        import mcd_host
        names = [m.name for p, pre in ((mcd_client, 'mcd_client.'), (mcd_host, 'mcd_host.'))
                 for m in pkgutil.walk_packages(p.__path__, pre)]
        for n in names:
            if not n.endswith('__main__') and not n.startswith('mcd_host.win'):   # Windows only
                importlib.import_module(n)
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
        from mcd_client.manager import app_icon
        assert not app_icon().pixmap(32, 32).isNull(), 'the SVG icon did not render (Qt svg plugin missing?)'
        from mcd_client.linkdialog import qr_pixmap
        assert not qr_pixmap('mcd://host?a=192.168.1.20%3A7420&c=123456').isNull()
        import pyte  # noqa: F401  (the terminal app needs it)
        from mcd_client import appimage, winupdate
        with open(out, 'w') as f:
            f.write('ok %d modules, appimage=%s, self-update=%s\n' % (len(names), appimage.active(), winupdate.supported()))
        app.quit()
        return 0
    except Exception:  # noqa: BLE001
        with open(out, 'w') as f:
            f.write(traceback.format_exc())
        return 1
