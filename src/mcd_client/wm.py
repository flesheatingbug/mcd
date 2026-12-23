"""Window management inside the drawn desktop: app windows with GNOME header bars or Windows title bars."""
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMdiArea, QMdiSubWindow, QMessageBox, QSizeGrip, QToolButton,
                               QVBoxLayout, QWidget)

from . import theme


class HeaderBar(QWidget):
    def __init__(self, win, title):
        super().__init__()
        self.setObjectName('HeaderBar')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.win = win
        self.start = QHBoxLayout()
        self.start.setSpacing(6)
        self.end = QHBoxLayout()
        self.end.setSpacing(6)
        self.title = QLabel(title)
        self.title.setObjectName('Title')
        self._drag = None
        if win.desk.look['shell'] == 'windows':
            self._windows_layout(win)
            return
        self.setFixedHeight(46)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)
        self.title.setAlignment(Qt.AlignCenter)
        lay.addLayout(self.start)
        lay.addStretch(1)
        lay.addWidget(self.title)
        lay.addStretch(1)
        lay.addLayout(self.end)
        for txt, tip, fn in (('–', 'Minimize', win.minimize), ('□', 'Maximize', win.toggle_max), ('✕', 'Close', win.close_window)):
            b = QToolButton()
            b.setObjectName('WinBtn')
            b.setText(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            lay.addWidget(b)

    def _windows_layout(self, win):
        """Icon, title and caption buttons on one line; the app's own controls in a command bar below."""
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(12, 0, 0, 0)
        top.setSpacing(0)
        icon = QLabel()
        icon.setPixmap(theme.icon(win.app_id).pixmap(16, 16))
        top.addWidget(icon)
        top.addSpacing(10)
        top.addWidget(self.title, 1)
        for name, tip, fn in (('min', 'Minimize', win.minimize), ('max', 'Maximize', win.toggle_max), ('close', 'Close', win.close_window)):
            b = QToolButton()
            b.setObjectName('CaptionClose' if name == 'close' else 'CaptionBtn')
            b.setIcon(theme.caption_icon(name))
            b.setFixedSize(46, 34)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            top.addWidget(b)
        v.addLayout(top)
        self.commands = QWidget()
        row = QHBoxLayout(self.commands)
        row.setContentsMargins(8, 4, 8, 6)
        row.setSpacing(6)
        row.addLayout(self.start, 1)
        row.addStretch(0)
        row.addLayout(self.end)
        self.commands.hide()
        v.addWidget(self.commands)

    def _add(self, layout, w):
        layout.addWidget(w)
        if hasattr(self, 'commands'):
            self.commands.show()

    def add_start(self, w):
        self._add(self.start, w)

    def add_end(self, w):
        self._add(self.end, w)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.win.activate()
            sub = self.win.sub
            if sub.isMaximized():
                self._drag = ('restore', e.globalPosition().toPoint())
            else:
                self._drag = ('move', e.globalPosition().toPoint() - sub.pos())

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        sub = self.win.sub
        gp = e.globalPosition().toPoint()
        if self._drag[0] == 'restore':
            if (gp - self._drag[1]).manhattanLength() < 12:
                return
            sub.showNormal()
            self._drag = ('move', QPoint(sub.width() // 2, 20))
            gp_local = sub.parentWidget().mapFromGlobal(gp)
            sub.move(gp_local - self._drag[1])
            self._drag = ('move', gp - sub.pos())
            return
        p = gp - self._drag[1]
        p.setY(max(0, p.y()))
        sub.move(p)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.win.toggle_max()


class AppWindow(QWidget):
    """Base for every app drawn on the desktop. Subclasses fill self.body and use self.header."""
    app_id = 'app'
    title = 'App'
    default_size = (900, 600)
    closed = Signal(object)

    def __init__(self, desk, title=None):
        super().__init__()
        self.desk = desk
        self.session = desk.session
        self.setObjectName('AppWindow')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.sub = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = HeaderBar(self, title or desk.app_title(type(self)))
        outer.addWidget(self.header)
        self.banner = QLabel()
        self.banner.setObjectName('Banner')
        self.banner.hide()
        outer.addWidget(self.banner)
        self.body = QWidget()
        outer.addWidget(self.body, 1)
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 2, 2)
        grip_row.addStretch(1)
        self.grip = QSizeGrip(self)
        grip_row.addWidget(self.grip)
        outer.addLayout(grip_row)
        self.session.status.connect(self._status)
        if self.session.online is False:
            self._status(False, '')

    def _status(self, ok, msg):
        if ok:
            self.banner.hide()
        else:
            self.banner.setText('Offline: showing the last synced state of %s. Changes are not possible until it is back.'
                                % self.session.hc['name'])
            self.banner.show()

    def set_title(self, t):
        self.header.title.setText(t)
        if self.sub:
            self.sub.setWindowTitle(t)

    def window_title(self):
        return self.header.title.text()

    # window actions
    def activate(self):
        self.desk.workspace.setActiveSubWindow(self.sub)
        self.sub.raise_()

    def minimize(self):
        self.sub.hide()
        self.desk.windows_changed.emit()

    def restore(self):
        self.sub.show()
        self.activate()

    def toggle_max(self):
        if self.sub.isMaximized():
            self.sub.showNormal()
        else:
            self.sub.showMaximized()

    def close_window(self):
        if self.can_close():
            self.sub.close()

    def can_close(self):
        return True

    def on_closed(self):
        pass

    # helpers for subclasses
    def error(self, err, what='That did not work'):
        if getattr(err, 'status', None) == 0 and self.session.online is False:
            return  # the offline banner already says so
        msg = getattr(err, 'message', None) or str(err)
        QMessageBox.warning(self, what, msg)

    def confirm(self, title, text, ok='Continue', destructive=False):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        b = box.addButton(ok, QMessageBox.DestructiveRole if destructive else QMessageBox.AcceptRole)
        box.addButton('Cancel', QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is b


class SubWindow(QMdiSubWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidget(app)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.SubWindow)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet('QMdiSubWindow { background: transparent; border: none; }')
        self.setWindowTitle(app.window_title())
        self.setWindowIcon(theme.icon(app.app_id))

    def closeEvent(self, e):
        if not self.app.can_close():
            e.ignore()
            return
        self.app.on_closed()
        self.app.closed.emit(self.app)
        super().closeEvent(e)


class Workspace(QMdiArea):
    def __init__(self, look):
        super().__init__()
        self.look = look
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._wp_size = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        s = self.viewport().size()
        if s != self._wp_size:
            self._wp_size = s
            self.setBackground(theme.wallpaper(s.width(), s.height(), self.look))
