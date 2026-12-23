"""The shell of a drawn Windows 11 desktop: a taskbar along the bottom and a Start menu above it.
They stand in for the GNOME top bar and Activities overview in desktop.py and answer to the same names."""
import time

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget

from . import theme
from .desktop import AppTile, Overview, TopBar

PINNED = ('files', 'terminal', 'docker', 'services', 'monitor', 'software', 'editor', 'settings')


class TaskButton(QToolButton):
    """An app on the taskbar, with a mark under it while it has a window: long for the one in front."""

    def __init__(self, app_id, tip):
        super().__init__()
        self.app_id, self.state = app_id, ''
        self.setIcon(theme.icon(app_id))
        self.setIconSize(QSize(26, 26))
        self.setFixedSize(42, 42)
        self.setToolTip(tip)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.state:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            front = self.state == 'front'
            p.setBrush(QColor('#0067c0' if front else '#8a8f98'))
            w = 16 if front else 6
            p.drawRoundedRect(QRectF((self.width() - w) / 2, self.height() - 4, w, 3), 1.5, 1.5)


class Taskbar(TopBar):
    def __init__(self, desk):
        QWidget.__init__(self)
        self.setObjectName('Taskbar')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(48)
        self.desk = desk
        self.activities = QToolButton()
        self.activities.setIcon(theme.start_icon(desk.look))
        self.activities.setIconSize(QSize(24, 24))
        self.activities.setFixedSize(42, 42)
        self.activities.setToolTip('Start')
        self.activities.setCheckable(True)
        self.activities.clicked.connect(desk.toggle_overview)
        self.apps = QHBoxLayout()
        self.apps.setSpacing(2)
        self.who, self.state, self.clock = QToolButton(), QToolButton(), QToolButton()
        self.who_menu, self.menu = QMenu(self), QMenu(self)
        for b, m in ((self.who, self.who_menu), (self.state, self.menu)):
            b.setPopupMode(QToolButton.InstantPopup)
            b.setMenu(m)
        self.who_menu.aboutToShow.connect(self._fill_accounts)
        left, right = QWidget(), QWidget()   # the same width on both sides keeps the apps in the middle
        rl = QHBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(2)
        rl.addStretch(1)
        for w in (self.who, desk.status_dot, self.state, self.clock):
            rl.addWidget(w)
        mid = QHBoxLayout()
        mid.setSpacing(2)
        mid.addWidget(self.activities)
        mid.addLayout(self.apps)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(left, 1)
        lay.addLayout(mid)
        lay.addWidget(right, 1)
        self.buttons = {}
        desk.windows_changed.connect(self.rebuild)
        desk.workspace.subWindowActivated.connect(lambda _s: self.rebuild())
        self.timer = self.startTimer(1000)
        self.tick()
        self.rebuild()

    def timerEvent(self, e):
        self.tick()

    def tick(self):
        t = time.localtime(self.desk.session.host_time())
        self.clock.setText(time.strftime('%H:%M\n%d/%m/%Y', t))
        self.clock.setToolTip(time.strftime('%A %d %B %Y', t) + '\nTime on %s (your time zone)' % self.desk.session.hc['name'])

    def set_account(self, info):
        self.who.setText(self.desk.session.account())
        self.who.setToolTip('You use this PC as %s' % self.desk.session.account())

    def set_status(self, online, name):
        super().set_status(online, name)
        self.state.setText(name)
        self.state.setStyleSheet('')
        self.desk.status_dot.setStyleSheet(self.desk.status_dot.styleSheet().replace('#57e389', '#2e9e5b'))

    def rebuild(self):
        wins = self.desk.app_windows()
        front = self.desk.workspace.activeSubWindow()
        front = front.widget() if front and front.isVisible() else None
        shown = [a for a in PINNED if self.desk.app_available(self.desk.registry[a])]
        shown += [w.app_id for w in wins if w.app_id not in shown]
        shown = list(dict.fromkeys(shown))
        if list(self.buttons) != shown:
            for b in self.buttons.values():
                self.apps.removeWidget(b)
                b.deleteLater()
            self.buttons = {}
            for a in shown:
                cls = self.desk.registry.get(a)
                b = self.buttons[a] = TaskButton(a, self.desk.app_title(cls) if cls else next(w.window_title() for w in wins if w.app_id == a))
                b.clicked.connect(lambda _=False, a=a: self.pressed(a))
                self.apps.addWidget(b)
        for a, b in self.buttons.items():
            b.state = 'front' if front and front.app_id == a else 'open' if any(w.app_id == a for w in wins) else ''
            b.update()

    def pressed(self, app_id):
        self.desk.hide_overview()
        wins = [w for w in self.desk.app_windows() if w.app_id == app_id]
        if not wins:
            self.desk.open_app(app_id)
        elif len(wins) == 1:
            w = wins[0]
            if self.desk.workspace.activeSubWindow() is w.sub and w.sub.isVisible():
                w.minimize()
            else:
                w.restore()
        else:
            m = QMenu(self)
            for w in wins:
                m.addAction(w.window_title(), w.restore)
            b = self.buttons[app_id]
            m.exec(b.mapToGlobal(QPoint(0, -m.sizeHint().height() - 6)))


class StartMenu(Overview):
    SIZE = (600, 430)

    def __init__(self, desk):
        QWidget.__init__(self, desk.workspace)
        self.desk, self.matches = desk, []
        self.setObjectName('StartMenu')
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        top = QVBoxLayout()
        top.setContentsMargins(30, 26, 30, 10)
        top.setSpacing(16)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search for apps')
        self.search.textChanged.connect(self.rebuild)
        self.search.returnPressed.connect(self.launch_first)
        top.addWidget(self.search)
        self.heading = QLabel()
        self.heading.setStyleSheet('font-weight: 600;')
        top.addWidget(self.heading)
        self.grid = QGridLayout()
        self.grid.setSpacing(4)
        top.addLayout(self.grid)
        top.addStretch(1)
        lay.addLayout(top, 1)
        foot = QWidget()
        foot.setObjectName('StartFoot')
        foot.setAttribute(Qt.WA_StyledBackground, True)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(24, 10, 24, 10)
        self.user = QLabel()
        fl.addWidget(self.user)
        fl.addStretch(1)
        self.power = QToolButton()
        self.power.setText('⏻')
        self.power.setToolTip('Leave this desktop (the PC stays on)')
        self.power.clicked.connect(desk.close)
        fl.addWidget(self.power)
        lay.addWidget(foot)
        self.hide()

    def place(self):
        area = self.desk.workspace.rect()
        w, h = min(self.SIZE[0], area.width() - 16), min(self.SIZE[1], area.height() - 16)
        self.setGeometry((area.width() - w) // 2, area.height() - h - 10, w, h)

    def rebuild(self):
        q = self.search.text().strip().lower()
        self.matches = [c for c in self.desk.registry.values() if self.desk.app_available(c) and
                        (not q or q in self.desk.app_title(c).lower() or any(q in k for k in getattr(c, 'keywords', ())))]
        self.heading.setText('Best match' if q and self.matches else 'No results' if q else 'Pinned')
        self.user.setText('\U0001F464  ' + self.desk.session.account())
        self._clear(self.grid)
        for i, c in enumerate(self.matches):
            t = AppTile(c, 40, self.desk.app_title(c))
            t.setFixedSize(126, 96)
            t.clicked.connect(lambda _=False, c=c: (self.desk.hide_overview(), self.desk.open_app(c.app_id)))
            self.grid.addWidget(t, i // 4, i % 4, Qt.AlignLeft | Qt.AlignTop)
        self.grid.setColumnStretch(4, 1)

    def mousePressEvent(self, e):
        e.accept()   # a click between the tiles keeps the menu open
