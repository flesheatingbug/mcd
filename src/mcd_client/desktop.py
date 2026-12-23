"""The drawn desktop for one host: top bar, workspace with app windows, Activities overview."""
import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from . import theme
from .wm import SubWindow, Workspace

RESOLUTIONS = ['window', 'fullscreen', '1280x720', '1366x768', '1600x900', '1920x1080', '2560x1440']


def app_registry():
    from .apps import docker, editor, files, monitor, services, settings, software, terminal, users
    reg = [files.FilesApp, terminal.TerminalApp, docker.DockerApp, services.ServicesApp, monitor.MonitorApp,
           software.SoftwareApp, editor.EditorApp, users.UsersApp, settings.SettingsApp]
    return {c.app_id: c for c in reg}


class TopBar(QWidget):
    def __init__(self, desk):
        super().__init__()
        self.setObjectName('TopBar')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(34)
        self.desk = desk
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        self.activities = QToolButton()
        self.activities.setText('Activities')
        self.activities.setCheckable(True)
        self.activities.clicked.connect(desk.toggle_overview)
        lay.addWidget(self.activities)
        lay.addStretch(1)
        self.clock = QToolButton()
        self.clock.setToolButtonStyle(Qt.ToolButtonTextOnly)
        lay.addWidget(self.clock)
        lay.addStretch(1)
        self.who = QToolButton()
        self.who.setObjectName('AccountChip')
        self.who.setPopupMode(QToolButton.InstantPopup)
        self.who_menu = QMenu(self)
        self.who.setMenu(self.who_menu)
        self.who_menu.aboutToShow.connect(self._fill_accounts)
        lay.addWidget(self.who)
        self.state = QToolButton()
        self.state.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.state.setMenu(self.menu)
        lay.addWidget(self.state)
        t = QTimer(self)
        t.timeout.connect(self.tick)
        t.start(1000)
        self.tick()

    def tick(self):
        ts = self.desk.session.host_time()
        self.clock.setText(time.strftime('%a %d %b  %H:%M', time.localtime(ts)))
        self.clock.setToolTip('Time on %s (your time zone)' % self.desk.session.hc['name'])

    def set_account(self, info):
        acc = (info or {}).get('account') or {}
        cur = self.desk.session.account() or acc.get('current') or '?'
        self.who.setText('\U0001F464 ' + cur)
        root = cur == 'root'
        self.who.setStyleSheet('QToolButton::menu-indicator { image: none; }' +
                               ('QToolButton { background: #c01c28; color: white; border-radius: 10px; padding: 1px 10px; }'
                                if root else ''))
        self.who.setToolTip('Acting as %s on this host%s. Click to switch account.'
                            % (cur, ' (administrator: be careful)' if root else ''))

    def _fill_accounts(self):
        m = self.who_menu
        m.clear()
        info = self.desk.session.last_info or {}
        acc = info.get('account') or {}
        cur = self.desk.session.account()
        t = m.addAction('Act on this host as…')
        t.setEnabled(False)
        for name in acc.get('allowed') or [cur]:
            a = m.addAction(('\u2713 ' if name == cur else '    ') + name + ('   (administrator)' if name == 'root' else ''))
            a.setEnabled(name != cur)
            a.triggered.connect(lambda _=False, n=name: self.desk.switch_account(n))
        if acc.get('default'):
            m.addSeparator()
            d = m.addAction('Default for this device: %s' % (acc.get('default')))
            d.setEnabled(False)
        m.addSeparator()
        if self.desk.app_available(self.desk.registry['users']):
            m.addAction('Users & Groups…', lambda: self.desk.open_app('users', reuse=True))

    def set_status(self, online, name):
        col = '#57e389' if online else ('#f66151' if online is False else '#c0bfbc')
        self.state.setText(name + '  \u23fb')
        self.state.setStyleSheet('QToolButton::menu-indicator { image: none; }')
        self.state.setToolTip('Connected' if online else 'Offline: showing the last synced state')
        self.desk.status_dot.setStyleSheet('color: %s; font-size: 14px; background: transparent;' % col)


class AppTile(QToolButton):
    def __init__(self, cls, size=72, title=None):
        super().__init__()
        self.setObjectName('AppTile')
        self.cls = cls
        self.setIcon(theme.icon(cls.app_id))
        self.setIconSize(QSize(size, size))
        self.setText(title or cls.title)
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setFixedSize(size + 64, size + 52)
        self.setCursor(Qt.PointingHandCursor)


class Overview(QWidget):
    def __init__(self, desk):
        super().__init__(desk.workspace)
        self.desk = desk
        self.setObjectName('Overview')
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 24, 40, 24)
        lay.setSpacing(18)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Type to search')
        self.search.setFixedWidth(360)
        self.search.textChanged.connect(self.rebuild)
        self.search.returnPressed.connect(self.launch_first)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.search)
        row.addStretch(1)
        lay.addLayout(row)
        self.wins_label = QLabel()
        self.wins_label.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.wins_label)
        self.wins = QHBoxLayout()
        self.wins.setSpacing(18)
        lay.addLayout(self.wins)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }')
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(10)
        scroll.setWidget(self.grid_host)
        lay.addWidget(scroll, 1)
        self.dash_row = QHBoxLayout()
        lay.addLayout(self.dash_row)
        self.hide()

    def show_over(self):
        self.place()
        self.search.clear()
        self.rebuild()
        self.show()
        self.raise_()
        self.search.setFocus()

    def place(self):
        self.setGeometry(self.desk.workspace.rect())

    def _clear(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            w = it.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._clear(it.layout())

    def rebuild(self):
        q = self.search.text().strip().lower()
        # open windows
        self._clear(self.wins)
        wins = self.desk.app_windows()
        self.wins_label.setText('' if wins else 'No open windows')
        self.wins_label.setVisible(not q)
        if not q:
            self.wins.addStretch(1)
            for w in wins:
                b = QToolButton()
                b.setObjectName('WinThumb')
                b.setIcon(theme.icon(w.app_id))
                b.setIconSize(QSize(48, 48))
                b.setText(w.window_title())
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setFixedSize(200, 120)
                b.clicked.connect(lambda _=False, w=w: (self.desk.hide_overview(), w.restore()))
                self.wins.addWidget(b)
            self.wins.addStretch(1)
        # app grid
        self._clear(self.grid)
        apps = [c for c in self.desk.registry.values() if self.desk.app_available(c) and
                (not q or q in c.title.lower() or any(q in k for k in getattr(c, 'keywords', ())))]
        self.matches = apps
        cols = max(1, (self.width() - 80) // 150)
        for i, c in enumerate(apps):
            t = AppTile(c, title=self.desk.app_title(c))
            t.clicked.connect(lambda _=False, c=c: (self.desk.hide_overview(), self.desk.open_app(c.app_id)))
            self.grid.addWidget(t, i // cols, i % cols, Qt.AlignCenter)
        self.grid.setRowStretch((len(apps) - 1) // cols + 1, 1)
        # dash
        self._clear(self.dash_row)
        self.dash_row.addStretch(1)
        dash = QWidget()
        dash.setObjectName('Dash')
        dash.setAttribute(Qt.WA_StyledBackground, True)
        dl = QHBoxLayout(dash)
        dl.setContentsMargins(10, 6, 10, 6)
        running = {w.app_id for w in wins}
        for aid in ('files', 'terminal', 'docker', 'services', 'monitor', 'software', 'editor'):
            c = self.desk.registry.get(aid)
            if not c or not self.desk.app_available(c):
                continue
            col = QVBoxLayout()
            col.setSpacing(0)
            b = QToolButton()
            b.setObjectName('DashButton')
            b.setIcon(theme.icon(aid))
            b.setIconSize(QSize(44, 44))
            b.setToolTip(c.title)
            b.clicked.connect(lambda _=False, a=aid: (self.desk.hide_overview(), self.desk.open_app(a, reuse=True)))
            col.addWidget(b)
            dot = QLabel('•' if aid in running else ' ')
            dot.setAlignment(Qt.AlignCenter)
            dot.setStyleSheet('color: white; font-size: 10px;')
            col.addWidget(dot)
            dl.addLayout(col)
        self.dash_row.addWidget(dash)
        self.dash_row.addStretch(1)

    def launch_first(self):
        if self.search.text().strip() and self.matches:
            self.desk.hide_overview()
            self.desk.open_app(self.matches[0].app_id)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.desk.hide_overview()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self.desk.hide_overview()


class DesktopWindow(QWidget):
    windows_changed = Signal()
    closed = Signal(str)

    def __init__(self, cfg, session):
        super().__init__()
        self.cfg = cfg
        self.session = session
        hc = session.hc
        info = session.last_info or {}
        osd = info.get('os', {})
        self.look = theme.look_for(osd.get('id') or hc.get('os_id'), osd.get('id_like', ''))
        self.windows_look = self.look['shell'] == 'windows'
        self.setObjectName('Desktop')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(theme.qss(self.look))
        self.setWindowTitle('%s — Mirror Clone Desktop' % hc['name'])
        self.setWindowIcon(theme.icon('computer'))
        self.registry = app_registry()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.status_dot = QLabel('●')
        self.workspace = Workspace(self.look)
        lay.addWidget(self.workspace, 1)
        self.workspace.subWindowActivated.connect(self._activated)
        if self.windows_look:
            from .winshell import StartMenu, Taskbar
            self.topbar = Taskbar(self)
            lay.addWidget(self.topbar)
            self.overview = StartMenu(self)
        else:
            self.topbar = TopBar(self)
            self.topbar.layout().insertWidget(self.topbar.layout().count() - 1, self.status_dot)
            lay.insertWidget(0, self.topbar)
            self.overview = Overview(self)
        self._build_menu()
        session.status.connect(self._status)
        session.info.connect(self._info)
        self._status(session.online, '')
        self.topbar.set_account(info)
        QShortcut(QKeySequence('Ctrl+Alt+A'), self, self.toggle_overview)
        QShortcut(QKeySequence('Ctrl+Alt+T'), self, lambda: self.open_app('terminal'))
        QShortcut(QKeySequence('Ctrl+Alt+E'), self, lambda: self.open_app('files'))
        self.apply_resolution(hc.get('resolution') or cfg.settings.get('resolution', 'window'))
        QTimer.singleShot(50, self.show_overview)

    def app_title(self, cls):
        """What this app is called on the host's OS (Files is File Explorer on Windows)."""
        return self.look.get('titles', {}).get(cls.app_id, cls.title)

    # ---------------------------------------------------------------- shell
    def _build_menu(self):
        m = self.topbar.menu
        m.clear()
        i = self.session.last_info or {}
        head = m.addAction('%s  ·  %s' % (self.session.hc['name'], i.get('os', {}).get('pretty', '…')))
        head.setEnabled(False)
        m.addSeparator()
        m.addAction('Sync now', self.session.sync)
        m.addAction('Settings', lambda: self.open_app('settings', reuse=True))
        res = m.addMenu('Desktop size')
        grp = QActionGroup(res)
        cur = self.session.hc.get('resolution') or self.cfg.settings.get('resolution', 'window')
        for r in RESOLUTIONS:
            a = QAction({'window': 'Follow window', 'fullscreen': 'Full screen'}.get(r, r.replace('x', ' × ')), res)
            a.setCheckable(True)
            a.setChecked(r == cur)
            a.triggered.connect(lambda _=False, r=r: self.set_resolution(r))
            grp.addAction(a)
            res.addAction(a)
        m.addSeparator()
        m.addAction('Close desktop', self.close)

    def set_resolution(self, r):
        self.session.hc['resolution'] = r
        self.cfg.save()
        self.apply_resolution(r)

    def apply_resolution(self, r):
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        if r == 'fullscreen':
            self.showFullScreen()
            return
        if self.isFullScreen():
            self.showNormal()
        if r and 'x' in r and r != 'window':
            w, h = (int(x) for x in r.split('x'))
            self.setFixedSize(w, h)
        elif self.width() < 400:
            self.resize(1440, 900)

    def _status(self, online, msg):
        self.topbar.set_status(online, self.session.hc['name'])

    def _info(self, info):
        self._build_menu()
        self.topbar.set_account(info)
        if getattr(self, '_reopen', None) and (info.get('account') or {}).get('current') == self.session.account():
            self._reopen_apps()

    def switch_account(self, name):
        """Like switching user on the host: windows close and reopen acting as the new account."""
        wins = self.app_windows()
        if any(not w.can_close() for w in wins):
            return
        reopen = [w.app_id for w in wins if w.app_id not in ('editor',)]
        for s in self.workspace.subWindowList():
            s.close()
        self._reopen = [a for a in dict.fromkeys(reopen) if a in self.registry]
        self.session.set_account(name)
        self.topbar.set_account(self.session.last_info)
        # reopen once the host has answered as the new account (home folder, rights...)
        QTimer.singleShot(8000, self._reopen_apps)

    def _reopen_apps(self):
        apps, self._reopen = getattr(self, '_reopen', []), []
        for aid in apps:
            self.open_app(aid)

    def _activated(self, sub):
        for s in self.workspace.subWindowList():
            s.widget().setProperty('active', 'true' if s is sub else 'false')
            s.widget().style().unpolish(s.widget())
            s.widget().style().polish(s.widget())

    def toggle_overview(self):
        if self.overview.isVisible():
            self.hide_overview()
        else:
            self.show_overview()

    def show_overview(self):
        self.topbar.activities.setChecked(True)
        self.overview.show_over()

    def hide_overview(self):
        self.topbar.activities.setChecked(False)
        self.overview.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.overview.isVisible():
            self.overview.place()

    def app_available(self, cls):
        f = (self.session.last_info or {}).get('features') or {}
        need = getattr(cls, 'needs', None)
        return not need or bool(f.get(need, True))

    def app_windows(self):
        return [s.widget() for s in self.workspace.subWindowList()]

    def open_app(self, app_id, reuse=False, **kw):
        if reuse or getattr(self.registry[app_id], 'single', False):
            for w in self.app_windows():
                if w.app_id == app_id:
                    w.restore()
                    return w
        return self.show_window(self.registry[app_id](self, **kw))

    def show_window(self, app):
        sub = SubWindow(app)
        app.sub = sub
        self.workspace.addSubWindow(sub)
        w, h = app.default_size
        area = self.workspace.size()
        w, h = min(w, area.width() - 20), min(h, area.height() - 20)
        sub.resize(w, h)
        n = len(self.app_windows()) - 1
        sub.move(max(0, (area.width() - w) // 2 + 28 * (n % 6) - 70), max(0, (area.height() - h) // 2 + 28 * (n % 6) - 70))
        app.closed.connect(lambda _a: self.windows_changed.emit())
        sub.show()
        app.activate()
        self.windows_changed.emit()
        return app

    def closeEvent(self, e):
        for w in self.app_windows():
            if not w.can_close():
                e.ignore()
                return
        for s in self.workspace.subWindowList():
            s.close()
        self.closed.emit(self.session.hc['id'])
        super().closeEvent(e)
