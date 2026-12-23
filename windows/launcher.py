"""Entry point of the packaged Windows app (MirrorCloneDesktop.exe)."""
import os
import sys

# a windowed exe has no console: give print() somewhere harmless to go
for _n in ('stdout', 'stderr'):
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, 'w'))


def smoke_test(out):
    """Used by the CI build: import every module and draw the icon, then report, without opening any window."""
    import importlib
    import pkgutil
    import traceback
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import mcd_client
        names = [m.name for m in pkgutil.walk_packages(mcd_client.__path__, 'mcd_client.')]
        for n in names:
            if not n.endswith('__main__'):      # that would start the app
                importlib.import_module(n)
        for n in ('server', 'control', 'links', 'win.cert'):   # the host agent and what it picks on Windows
            importlib.import_module('mcd_host.' + n)
        from cryptography.hazmat.primitives.asymmetric import ec
        ec.generate_private_key(ec.SECP256R1())
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
        from mcd_client.manager import app_icon
        assert not app_icon().pixmap(32, 32).isNull(), 'the SVG icon did not render (Qt svg plugin missing?)'
        from mcd_client import osdeps
        assert osdeps.WINDOWS and osdeps.FROZEN
        with open(out, 'w') as f:
            f.write('ok %d modules, config in %s\n' % (len(names), osdeps.config_dir()))
        app.quit()
        return 0
    except Exception:
        with open(out, 'w') as f:
            f.write(traceback.format_exc())
        return 1


if __name__ == '__main__':
    if os.environ.get('MCD_SMOKE_TEST'):
        sys.exit(smoke_test(os.environ['MCD_SMOKE_TEST']))
    try:                                 # the merged program: `mcd` opens the client, `mcd host ...` hosts
        from mcd.__main__ import main
    except ImportError:
        from mcd_client.main import main
    sys.exit(main())
