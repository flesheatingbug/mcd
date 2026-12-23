"""Looks for drawn desktops. The host's OS picks the look; everything is drawn by the client."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient

# A look = colours and shell layout. 'gnome' is what a stock Debian desktop looks like.
LOOKS = {
    'debian': {'shell': 'gnome', 'accent': '#3584e4', 'brand': '#d70751', 'wall_top': '#1b2238', 'wall_bottom': '#3a0f2a',
               'label': 'Debian'},
    'ubuntu': {'shell': 'gnome', 'accent': '#e95420', 'brand': '#e95420', 'wall_top': '#2c001e', 'wall_bottom': '#77216f',
               'label': 'Ubuntu'},
    'arch': {'shell': 'gnome', 'accent': '#1793d1', 'brand': '#1793d1', 'wall_top': '#0f1a24', 'wall_bottom': '#123a52',
             'label': 'Arch'},
    'linux': {'shell': 'gnome', 'accent': '#3584e4', 'brand': '#3584e4', 'wall_top': '#1e2430', 'wall_bottom': '#2b3a4d',
              'label': 'Linux'},
    'windows': {'shell': 'windows', 'accent': '#0067c0', 'brand': '#4cc2ff', 'wall_top': '#0a2a66', 'wall_bottom': '#0b6fc9',
                'label': 'Windows', 'titles': {'files': 'File Explorer', 'terminal': 'Terminal', 'monitor': 'Task Manager', 'software': 'Apps',
                                               'editor': 'Notepad'}},
}


def look_for(os_id, id_like=''):
    ids = [os_id or ''] + (id_like or '').split()
    for i in ids:
        if i in LOOKS:
            return dict(LOOKS[i], id=i)
        if i in ('cachyos', 'endeavouros', 'manjaro', 'garuda'):
            return dict(LOOKS['arch'], id='arch')
    return dict(LOOKS['linux'], id='linux')


def qss(look):
    return gnome_qss(look) + (WINDOWS_QSS % {'a': look['accent']} if look['shell'] == 'windows' else '')


def gnome_qss(look):
    a = look['accent']
    return """
#Desktop { background: #000; }
#TopBar { background: #000; }
#TopBar QLabel, #TopBar QToolButton { color: #f6f5f4; font-weight: 600; background: transparent; border: none;
    border-radius: 14px; padding: 3px 12px; }
#TopBar QToolButton:hover { background: rgba(255,255,255,0.16); }
#TopBar QToolButton:pressed, #TopBar QToolButton:checked { background: rgba(255,255,255,0.28); }
#Overview { background: rgba(20,20,24,0.80); }
#Overview QLineEdit { background: rgba(255,255,255,0.12); color: #fff; border: 1px solid rgba(255,255,255,0.15);
    border-radius: 18px; padding: 8px 16px; font-size: 12pt; selection-background-color: %(a)s; }
#Overview QLabel { color: #f6f5f4; }
#AppTile { background: transparent; border: none; border-radius: 16px; color: #fff; padding: 8px; }
#AppTile:hover { background: rgba(255,255,255,0.12); }
#Dash { background: rgba(255,255,255,0.10); border-radius: 22px; }
#DashButton { background: transparent; border: none; border-radius: 12px; padding: 6px; }
#DashButton:hover { background: rgba(255,255,255,0.15); }
#WinThumb { background: #fafafa; border: 3px solid transparent; border-radius: 12px; }
#WinThumb:hover { border-color: %(a)s; }
#WinThumb QLabel { color: #2e3436; background: transparent; }

#AppWindow { background: #fafafa; border: 1px solid rgba(0,0,0,0.25); border-radius: 12px; }
#AppWindow[active="true"] { border: 1px solid rgba(0,0,0,0.45); }
#HeaderBar { background: #ebebeb; border-top-left-radius: 12px; border-top-right-radius: 12px;
    border-bottom: 1px solid #d6d6d6; }
#AppWindow[active="false"] #HeaderBar { background: #fafafa; }
#HeaderBar QLabel#Title { font-weight: bold; color: #2e3436; }
#HeaderBar QToolButton, #AppWindow QPushButton { background: #e1e1e1; border: none; border-radius: 6px;
    padding: 5px 10px; color: #2e3436; }
#HeaderBar QToolButton:hover, #AppWindow QPushButton:hover { background: #d4d4d4; }
#HeaderBar QToolButton:pressed, #AppWindow QPushButton:pressed, #HeaderBar QToolButton:checked { background: #c8c8c8; }
#HeaderBar QToolButton#WinBtn { background: #dadada; border-radius: 12px; padding: 0; min-width: 24px; max-width: 24px;
    min-height: 24px; max-height: 24px; }
#HeaderBar QToolButton#WinBtn:hover { background: #cbcbcb; }
#AppWindow QPushButton[suggested="true"] { background: %(a)s; color: white; }
#AppWindow QPushButton[destructive="true"] { background: #e01b24; color: white; }
#AppWindow QPushButton:disabled { color: #9a9996; background: #ededed; }
#AppWindow QLineEdit, #AppWindow QComboBox, #AppWindow QSpinBox { background: #ffffff; border: 1px solid #cdc7c2;
    border-radius: 6px; padding: 5px 8px; color: #2e3436; selection-background-color: %(a)s; }
#AppWindow QLineEdit:focus { border: 2px solid %(a)s; padding: 4px 7px; }
#AppWindow QTreeView, #AppWindow QTableView, #AppWindow QListView, #AppWindow QPlainTextEdit, #AppWindow QTextEdit {
    background: #ffffff; border: none; color: #2e3436; selection-background-color: %(a)s; selection-color: white;
    alternate-background-color: #f6f5f4; }
#AppWindow QHeaderView::section { background: #fafafa; color: #5e5c64; border: none; border-bottom: 1px solid #e0e0e0;
    padding: 6px; font-weight: 600; }
#AppWindow QTabWidget::pane { border: none; }
#AppWindow QTabBar::tab { background: transparent; padding: 7px 16px; color: #5e5c64; border: none;
    border-bottom: 3px solid transparent; }
#AppWindow QTabBar::tab:selected { color: #2e3436; border-bottom: 3px solid %(a)s; font-weight: 600; }
#AppWindow QLabel { color: #2e3436; }
#AppWindow QScrollArea, #AppWindow QScrollArea > QWidget > QWidget { background: #fafafa; border: none; }
#Sidebar { background: #ebebeb; border: none; border-right: 1px solid #d6d6d6; border-bottom-left-radius: 12px; }
#Sidebar::item { padding: 7px 10px; border-radius: 6px; color: #2e3436; }
#Sidebar::item:selected { background: #d8d8d8; color: #2e3436; }
#Banner { background: #f8e45c; color: #2e3436; padding: 6px 12px; }
#Card { background: #ffffff; border: 1px solid #e0e0e0; border-radius: 12px; }
#Muted { color: #77767b; }
QMenu { background: #ffffff; border: 1px solid #cdc7c2; border-radius: 8px; padding: 6px; color: #2e3436; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background: %(a)s; color: white; }
QMenu::separator { height: 1px; background: #e0e0e0; margin: 4px 6px; }
QToolTip { background: #303030; color: #ffffff; border: none; padding: 4px 8px; border-radius: 6px; }
""" % {'a': a}


# Windows 11, on top of the shared rules above
WINDOWS_QSS = """
#Taskbar { background: #e9eef6; border-top: 1px solid #cfd6e0; }
#Taskbar QToolButton { background: transparent; border: none; border-radius: 6px; color: #1b1b1b; padding: 2px 8px; }
#Taskbar QToolButton:hover { background: rgba(255,255,255,0.75); }
#Taskbar QToolButton:pressed, #Taskbar QToolButton:checked { background: rgba(255,255,255,0.95); }
#Taskbar QToolButton::menu-indicator { image: none; }
#StartMenu { background: #f3f6fb; border: 1px solid #c4ccd8; border-radius: 10px; }
#StartMenu QLabel { color: #1b1b1b; background: transparent; }
#StartMenu QLineEdit { background: #ffffff; color: #1b1b1b; border: 1px solid #d5dbe4; border-bottom: 2px solid %(a)s; border-radius: 16px;
    padding: 7px 16px; selection-background-color: %(a)s; }
#StartMenu #AppTile { color: #1b1b1b; border-radius: 6px; }
#StartMenu #AppTile:hover { background: #ffffff; }
#StartFoot { background: #e7ecf4; border-top: 1px solid #d5dbe4; border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }
#StartFoot QToolButton { background: transparent; border: none; border-radius: 6px; padding: 6px 12px; color: #1b1b1b; }
#StartFoot QToolButton:hover { background: #ffffff; }
#StartFoot QToolButton::menu-indicator { image: none; }

#AppWindow { background: #f9f9f9; border: 1px solid #b5bcc6; border-radius: 8px; }
#AppWindow[active="true"] { border: 1px solid #8a929e; }
#HeaderBar { background: #eaf0f8; border-top-left-radius: 8px; border-top-right-radius: 8px; border-bottom: 1px solid #dde2ea; }
#AppWindow[active="false"] #HeaderBar { background: #f3f3f3; }
#HeaderBar QLabel#Title { font-weight: normal; color: #1b1b1b; }
#HeaderBar QToolButton#CaptionBtn, #HeaderBar QToolButton#CaptionClose { background: transparent; border: none; border-radius: 0; padding: 0; }
#HeaderBar QToolButton#CaptionBtn:hover { background: rgba(0,0,0,0.08); }
#HeaderBar QToolButton#CaptionClose { border-top-right-radius: 7px; }
#HeaderBar QToolButton#CaptionClose:hover { background: #e81123; }
#HeaderBar QToolButton { background: transparent; border-radius: 4px; }
#HeaderBar QToolButton:hover { background: rgba(0,0,0,0.06); }
#AppWindow QPushButton { background: #ffffff; border: 1px solid #d1d1d1; border-radius: 4px; color: #1b1b1b; }
#AppWindow QPushButton:hover { background: #f3f3f3; }
#AppWindow QPushButton[suggested="true"] { background: %(a)s; border-color: %(a)s; color: white; }
#AppWindow QPushButton[destructive="true"] { background: #c42b1c; border-color: #c42b1c; color: white; }
#AppWindow QPushButton:disabled { color: #a0a0a0; background: #f5f5f5; border-color: #e3e3e3; }
#AppWindow QLineEdit, #AppWindow QComboBox, #AppWindow QSpinBox { border: 1px solid #d1d1d1; border-bottom: 1px solid #8a8a8a; border-radius: 4px; color: #1b1b1b; }
#AppWindow QLineEdit:focus { border: 1px solid #d1d1d1; border-bottom: 2px solid %(a)s; padding: 5px 8px 4px 8px; }
#AppWindow QTreeView, #AppWindow QTableView, #AppWindow QListView { selection-background-color: #cce4f7; selection-color: #1b1b1b;
    alternate-background-color: #ffffff; }
#Sidebar { background: #f3f6fb; border-right: 1px solid #e2e6ec; border-bottom-left-radius: 8px; }
#Sidebar::item { border-radius: 4px; }
#Sidebar::item:hover { background: #e6ebf3; }
#Sidebar::item:selected { background: #dbe4f0; color: #1b1b1b; }
#Card { border-radius: 6px; }
QMenu { border-radius: 6px; padding: 4px; }
QMenu::item { border-radius: 4px; }
QMenu::item:selected { background: #e9edf3; color: #1b1b1b; }
"""


def windows_wallpaper(w, h, look):
    """Overlapping blue petals, painted here like the other wallpapers (no image files)."""
    pm = QPixmap(max(w, 1), max(h, 1))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    bg = QRadialGradient(QPointF(w * 0.5, h * 0.6), max(w, h) * 0.75)
    bg.setColorAt(0, QColor('#cfe6fb'))
    bg.setColorAt(1, QColor('#8fb8e6'))
    p.fillRect(0, 0, w, h, bg)
    r = min(w, h) * 0.62
    p.translate(w * 0.5, h * 0.98)
    for i in range(9):
        a = -78 + i * 19.5
        p.save()
        p.rotate(a)
        path = QPainterPath()
        path.moveTo(0, 0)
        path.cubicTo(-r * 0.42, -r * 0.35, -r * 0.34, -r * 1.05, r * 0.05, -r * 1.22)
        path.cubicTo(r * 0.40, -r * 0.95, r * 0.32, -r * 0.30, 0, 0)
        g = QLinearGradient(-r * 0.3, -r, r * 0.35, 0)
        g.setColorAt(0, QColor(look['brand']))
        g.setColorAt(0.55, QColor(look['wall_bottom']))
        g.setColorAt(1, QColor(look['wall_top']))
        p.setOpacity(0.88)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1.5))
        p.setBrush(g)
        p.drawPath(path)
        p.restore()
    p.end()
    return pm


def caption_icon(name):
    pm = QPixmap(40, 40)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor('#1b1b1b'), 1))
    if name == 'min':
        p.drawLine(QPointF(5, 10.5), QPointF(15, 10.5))
    elif name == 'max':
        p.drawRoundedRect(QRectF(5.5, 5.5, 9, 9), 1.5, 1.5)
    else:
        p.drawLine(QPointF(5.5, 5.5), QPointF(14.5, 14.5))
        p.drawLine(QPointF(14.5, 5.5), QPointF(5.5, 14.5))
    p.end()
    return QIcon(pm)


def start_icon(look):
    """Four panes, for the start button."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(look['accent']))
    for x in (6, 34):
        for y in (6, 34):
            p.drawRoundedRect(QRectF(x, y, 24, 24), 2, 2)
    p.end()
    return QIcon(pm)


def wallpaper(w, h, look):
    """Abstract wallpaper painted at the drawn desktop's size (no image files)."""
    if look['shell'] == 'windows':
        return windows_wallpaper(w, h, look)
    pm = QPixmap(max(w, 1), max(h, 1))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, w * 0.4, h)
    g.setColorAt(0, QColor(look['wall_top']))
    g.setColorAt(1, QColor(look['wall_bottom']))
    p.fillRect(0, 0, w, h, g)
    rg = QRadialGradient(QPointF(w * 0.72, h * 0.38), max(w, h) * 0.55)
    c = QColor(look['brand'])
    c.setAlpha(90)
    rg.setColorAt(0, c)
    rg.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, w, h, rg)
    # soft flowing ribbons
    for i in range(7):
        path = QPainterPath()
        y0 = h * (0.25 + i * 0.07)
        path.moveTo(-50, y0)
        path.cubicTo(w * 0.3, y0 - h * 0.25, w * 0.55, y0 + h * 0.35, w + 50, y0 - h * 0.05 * i)
        col = QColor(look['brand'] if i % 2 else '#ffffff')
        col.setAlpha(26 if i % 2 else 12)
        p.setPen(QPen(col, 2 + i * 1.5))
        p.drawPath(path)
    p.end()
    return pm


# ---------------------------------------------------------------- icons
THEME_NAMES = {
    'files': ['system-file-manager', 'org.gnome.Nautilus', 'folder'],
    'terminal': ['utilities-terminal', 'org.gnome.Terminal', 'terminal'],
    'docker': ['docker', 'docker-desktop', 'application-x-docker'],
    'services': ['preferences-system-services', 'system-run', 'applications-system'],
    'monitor': ['utilities-system-monitor', 'org.gnome.SystemMonitor', 'ksysguard'],
    'software': ['system-software-install', 'org.gnome.Software', 'plasmadiscover'],
    'editor': ['accessories-text-editor', 'org.gnome.TextEditor', 'kate'],
    'settings': ['preferences-system', 'org.gnome.Settings', 'systemsettings'],
    'users': ['system-users', 'preferences-system-users', 'user-info', 'system-config-users'],
    'logs': ['utilities-log-viewer', 'org.gnome.Logs', 'text-x-log'],
    'folder': ['folder'], 'home': ['user-home', 'folder-home'], 'trash': ['user-trash'],
    'computer': ['drive-harddisk', 'computer'], 'desktop': ['user-desktop', 'folder-desktop'],
    'documents': ['folder-documents'], 'downloads': ['folder-download'], 'music': ['folder-music'],
    'pictures': ['folder-pictures'], 'videos': ['folder-videos'],
    'file': ['text-x-generic', 'application-octet-stream'], 'link': ['emblem-symbolic-link', 'inode-symlink'],
    'text': ['text-x-generic'], 'image': ['image-x-generic'], 'archive': ['package-x-generic'],
    'script': ['text-x-script', 'application-x-shellscript'], 'audio': ['audio-x-generic'], 'video': ['video-x-generic'],
    'pdf': ['application-pdf'],
}
TILE = {  # fallback painted icons: colour, glyph
    'files': ('#3584e4', '▤'), 'terminal': ('#3d3846', '>_'), 'docker': ('#2496ed', '⚓'),
    'services': ('#8f5bd9', '⚙'), 'monitor': ('#2ec27e', '≈'), 'software': ('#e66100', '⬇'),
    'editor': ('#f6d32d', '✎'), 'settings': ('#77767b', '⚙'), 'users': ('#1c71d8', '\u263a'), 'logs': ('#c01c28', '≡'),
    'folder': ('#62a0ea', ''), 'file': ('#deddda', ''), 'home': ('#62a0ea', '\u2302'), 'trash': ('#9a9996', '\u2672'),
    'computer': ('#5e5c64', '\u25a3'), 'desktop': ('#62a0ea', '\u25ad'), 'documents': ('#62a0ea', '\u2263'),
    'downloads': ('#62a0ea', '\u2193'), 'music': ('#62a0ea', '\u266a'), 'pictures': ('#62a0ea', '\u25a8'),
    'videos': ('#62a0ea', '\u25b6'),
}
_cache = {}


def _painted(name, size=64):
    col, glyph = TILE.get(name, ('#9a9996', name[:1].upper()))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(size * 0.06, size * 0.06, size * 0.88, size * 0.88)
    g = QLinearGradient(0, 0, 0, size)
    c = QColor(col)
    g.setColorAt(0, c.lighter(115))
    g.setColorAt(1, c.darker(110))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(r, size * 0.2, size * 0.2)
    if glyph:
        f = QFont()
        f.setBold(True)
        f.setPixelSize(int(size * (0.34 if len(glyph) > 1 else 0.48)))
        p.setFont(f)
        p.setPen(QColor('#2e3436') if name == 'editor' else QColor('white'))
        p.drawText(r, Qt.AlignCenter, glyph)
    p.end()
    return QIcon(pm)


def icon(name):
    if name in _cache:
        return _cache[name]
    ic = None
    for n in THEME_NAMES.get(name, [name]):
        if QIcon.hasThemeIcon(n):
            ic = QIcon.fromTheme(n)
            break
    _cache[name] = ic or _painted(name)
    return _cache[name]


def file_icon(entry):
    t = entry.get('type')
    if t in ('dir', 'dirlink'):
        return icon('folder')
    mime = entry.get('mime') or ''
    n = entry.get('name', '').lower()
    if mime.startswith('image/'):
        return icon('image')
    if mime.startswith('audio/'):
        return icon('audio')
    if mime.startswith('video/'):
        return icon('video')
    if mime == 'application/pdf':
        return icon('pdf')
    if n.endswith(('.tar', '.gz', '.xz', '.zst', '.zip', '.7z', '.bz2', '.deb')):
        return icon('archive')
    if n.endswith(('.sh', '.py', '.pl', '.rb', '.ps1', '.bat', '.cmd')):
        return icon('script')
    return icon('file')


def human(n):
    n = float(n or 0)
    for u in ('B', 'kB', 'MB', 'GB', 'TB'):
        if n < 1000 or u == 'TB':
            return ('%d %s' if u == 'B' else '%.1f %s') % (n, u)
        n /= 1000
