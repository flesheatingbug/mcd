# PyInstaller spec for the Windows app. Build with windows\build.ps1 (or: pyinstaller windows\mcd.spec).
import os

HERE = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(HERE)
# the code lives in src/ (merged host + client) or, in older checkouts, client/
SRC = next(p for p in (os.path.join(ROOT, 'src'), os.path.join(ROOT, 'client')) if os.path.isdir(os.path.join(p, 'mcd_client')))

datas = [(os.path.join(SRC, 'mcd_client', 'mcd-client.svg'), 'mcd_client')]
hidden = ['pyte']
for pkg in ('mcd', 'mcd_client', 'mcd_host'):
    if os.path.isdir(os.path.join(SRC, pkg)):
        hidden.append(pkg)

a = Analysis(
    [os.path.join(HERE, 'launcher.py')],
    pathex=[SRC],
    datas=datas,
    hiddenimports=hidden,
    excludes=['tkinter', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.Qt3DCore',
              'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtMultimedia', 'PySide6.QtPdf', 'PySide6.QtCharts',
              'PySide6.QtDataVisualization', 'PySide6.QtBluetooth', 'PySide6.QtPositioning', 'PySide6.QtSensors'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='MirrorCloneDesktop',
    icon=os.path.join(HERE, 'mcd.ico'),
    version=os.path.join(HERE, 'version_info.txt') if os.path.exists(os.path.join(HERE, 'version_info.txt')) else None,
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name='MirrorCloneDesktop', upx=False)
