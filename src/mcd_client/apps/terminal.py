"""Terminal: a shell on the host. Only text and key presses cross the wire; the screen is drawn here with pyte."""
import shlex
import threading

import pyte
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QKeySequence, QPainter
from PySide6.QtWidgets import QMenu, QToolButton, QVBoxLayout, QWidget

from .. import tasks
from ..wm import AppWindow
from .common import shown_path

PALETTE = {  # GNOME Terminal (Tango-ish) colours
    'black': '#171421', 'red': '#c01c28', 'green': '#26a269', 'brown': '#a2734c', 'yellow': '#a2734c', 'blue': '#12488b',
    'magenta': '#a347ba', 'cyan': '#2aa1b3', 'white': '#d0cfcc',
    'brightblack': '#5e5c64', 'brightred': '#f66151', 'brightgreen': '#33d17a', 'brightbrown': '#e9ad0c',
    'brightyellow': '#e9ad0c', 'brightblue': '#2a7bde', 'brightmagenta': '#c061cb', 'brightcyan': '#33c7de',
    'brightwhite': '#ffffff',
}
FG, BG = '#ffffff', '#1e1e1e'

KEYS = {
    Qt.Key_Return: b'\r', Qt.Key_Enter: b'\r', Qt.Key_Backspace: b'\x7f', Qt.Key_Tab: b'\t', Qt.Key_Escape: b'\x1b',
    Qt.Key_Home: b'\x1b[H', Qt.Key_End: b'\x1b[F', Qt.Key_PageUp: b'\x1b[5~', Qt.Key_PageDown: b'\x1b[6~',
    Qt.Key_Delete: b'\x1b[3~', Qt.Key_Insert: b'\x1b[2~', Qt.Key_Backtab: b'\x1b[Z',
    Qt.Key_F1: b'\x1bOP', Qt.Key_F2: b'\x1bOQ', Qt.Key_F3: b'\x1bOR', Qt.Key_F4: b'\x1bOS', Qt.Key_F5: b'\x1b[15~',
    Qt.Key_F6: b'\x1b[17~', Qt.Key_F7: b'\x1b[18~', Qt.Key_F8: b'\x1b[19~', Qt.Key_F9: b'\x1b[20~',
    Qt.Key_F10: b'\x1b[21~', Qt.Key_F11: b'\x1b[23~', Qt.Key_F12: b'\x1b[24~',
}
ARROWS = {Qt.Key_Up: b'A', Qt.Key_Down: b'B', Qt.Key_Right: b'C', Qt.Key_Left: b'D'}


class Screen(pyte.HistoryScreen):
    def __init__(self, cols, rows, reply):
        super().__init__(cols, rows, history=5000, ratio=0.3)
        self._reply = reply

    def write_process_input(self, data):
        self._reply(data.encode())


class _Pipe(QObject):
    data = Signal(bytes)
    ended = Signal(str)


class TermView(QWidget):
    def __init__(self, write, resize):
        super().__init__()
        self.write = write
        self.on_resize = resize
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        f.setPointSizeF(max(10.0, f.pointSizeF()))
        f.setStyleHint(QFont.Monospace)
        self.setFont(f)
        self.fm = QFontMetrics(f)
        self.cw = max(1, self.fm.horizontalAdvance('M'))
        self.ch = max(1, self.fm.height())
        self.screen = Screen(80, 24, self.write)
        self.stream = pyte.ByteStream(self.screen)
        self.redraw = QTimer(self)
        self.redraw.setSingleShot(True)
        self.redraw.timeout.connect(self.update)
        self.ended = False
        self.sel = None  # (start(col,row), end(col,row)) in screen coords
        self.setMinimumSize(200, 100)

    def feed(self, data):
        if self.screen.history.position < self.screen.history.size and getattr(self.screen.history, 'top', None):
            pass
        self.stream.feed(data)
        if not self.redraw.isActive():
            self.redraw.start(12)

    def grid_size(self):
        return max(10, (self.width() - 8) // self.cw), max(3, (self.height() - 8) // self.ch)

    def resizeEvent(self, e):
        cols, rows = self.grid_size()
        if (cols, rows) != (self.screen.columns, self.screen.lines):
            self.screen.resize(rows, cols)
            self.on_resize(cols, rows)
        super().resizeEvent(e)

    def _color(self, c, default, bold=False):
        if c == 'default':
            return QColor(default)
        if c in PALETTE:
            if bold and not c.startswith('bright'):
                c = 'bright' + c
            return QColor(PALETTE.get(c, default))
        if len(c) == 6:
            return QColor('#' + c)
        return QColor(default)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        p.setFont(self.font())
        base = self.fm.ascent()
        bold_font = QFont(self.font())
        bold_font.setBold(True)
        scr = self.screen
        sel = self._norm_sel()
        for y in range(scr.lines):
            line = scr.buffer[y]
            x = 0
            while x < scr.columns:
                ch = line[x]
                fg = self._color(ch.fg, FG, ch.bold)
                bg = self._color(ch.bg, BG)
                if ch.reverse:
                    fg, bg = bg, fg
                if sel and self._in_sel(sel, x, y):
                    fg, bg = QColor('#ffffff'), QColor('#3584e4')
                # gather a run with identical attributes
                run = [ch.data]
                x2 = x + 1
                while x2 < scr.columns:
                    c2 = line[x2]
                    if (c2.fg, c2.bg, c2.bold, c2.reverse, c2.underscore) != (ch.fg, ch.bg, ch.bold, ch.reverse, ch.underscore) or \
                            (sel and self._in_sel(sel, x2, y) != self._in_sel(sel, x, y)):
                        break
                    run.append(c2.data)
                    x2 += 1
                px, py = 4 + x * self.cw, 4 + y * self.ch
                if bg != QColor(BG):
                    p.fillRect(px, py, (x2 - x) * self.cw, self.ch, bg)
                text = ''.join(run)
                if text.strip():
                    p.setFont(bold_font if ch.bold else self.font())
                    p.setPen(fg)
                    for i, c in enumerate(text):  # per cell, so wide glyphs never shift the grid
                        if c != ' ':
                            p.drawText(px + i * self.cw, py + base, c)
                if ch.underscore:
                    p.setPen(fg)
                    p.drawLine(px, py + self.ch - 1, px + (x2 - x) * self.cw, py + self.ch - 1)
                x = x2
        if not scr.cursor.hidden and not self.ended:
            cx, cy = 4 + scr.cursor.x * self.cw, 4 + scr.cursor.y * self.ch
            if self.hasFocus():
                p.fillRect(cx, cy, self.cw, self.ch, QColor(255, 255, 255, 170))
            else:
                p.setPen(QColor('#ffffff'))
                p.drawRect(cx, cy, self.cw - 1, self.ch - 1)
        p.end()

    # selection and clipboard
    def _cell(self, pos):
        return (max(0, min(self.screen.columns - 1, int((pos.x() - 4) // self.cw))),
                max(0, min(self.screen.lines - 1, int((pos.y() - 4) // self.ch))))

    def _norm_sel(self):
        if not self.sel or self.sel[0] == self.sel[1]:
            return None
        a, b = self.sel
        return (a, b) if (a[1], a[0]) <= (b[1], b[0]) else (b, a)

    @staticmethod
    def _in_sel(sel, x, y):
        (ax, ay), (bx, by) = sel
        if y < ay or y > by:
            return False
        if ay == by:
            return ax <= x < bx
        if y == ay:
            return x >= ax
        if y == by:
            return x < bx
        return True

    def selected_text(self):
        sel = self._norm_sel()
        if not sel:
            return ''
        (ax, ay), (bx, by) = sel
        out = []
        for y in range(ay, by + 1):
            line = self.screen.buffer[y]
            x0 = ax if y == ay else 0
            x1 = bx if y == by else self.screen.columns
            out.append(''.join(line[x].data for x in range(x0, x1)).rstrip())
        return '\n'.join(out)

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.LeftButton:
            c = self._cell(e.position())
            self.sel = (c, c)
            self.update()
        elif e.button() == Qt.MiddleButton:
            self.paste(QGuiApplication.clipboard().text(QGuiApplication.clipboard().Mode.Selection))

    def mouseMoveEvent(self, e):
        if self.sel and e.buttons() & Qt.LeftButton:
            self.sel = (self.sel[0], self._cell(e.position()))
            self.update()

    def mouseReleaseEvent(self, e):
        t = self.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t, QGuiApplication.clipboard().Mode.Selection)

    def wheelEvent(self, e):
        if e.angleDelta().y() > 0:
            self.screen.prev_page()
        else:
            self.screen.next_page()
        self.update()

    def copy(self):
        t = self.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t)

    quote_path = staticmethod(shlex.quote)

    def paste(self, text=None):
        if text is None:
            from .. import clipboard
            c = clipboard.read()
            if c['host'] or c['local']:  # files: paste their paths, quoted, like a desktop terminal does
                paths = c['host']['paths'] if c['host'] else c['local']
                text = ' '.join(self.quote_path(p) for p in paths) + ' '
            else:
                text = c['text']
        if text:
            if 2004 << 5 in self.screen.mode or 2004 in self.screen.mode:
                self.write(b'\x1b[200~' + text.encode() + b'\x1b[201~')
            else:
                self.write(text.replace('\n', '\r').encode())

    def contextMenuEvent(self, e):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        a = m.addAction('Copy', self.copy)
        a.setEnabled(bool(self.selected_text()))
        m.addAction('Paste', self.paste)
        m.addSeparator()
        m.addAction('Select All', self.select_all)
        m.exec(e.globalPos())

    def select_all(self):
        self.sel = ((0, 0), (self.screen.columns, self.screen.lines - 1))
        self.update()

    def focusNextPrevChild(self, nxt):
        return False  # Tab belongs to the shell

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        ctrl, shift, alt = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier), bool(mods & Qt.AltModifier)
        if ctrl and shift and k == Qt.Key_C:
            return self.copy()
        if ctrl and shift and k == Qt.Key_V:
            return self.paste()
        if shift and k in (Qt.Key_PageUp, Qt.Key_PageDown):
            (self.screen.prev_page if k == Qt.Key_PageUp else self.screen.next_page)()
            return self.update()
        if self.sel:
            self.sel = None
        if self.screen.history.position < self.screen.history.size:
            while self.screen.history.position < self.screen.history.size:
                before = self.screen.history.position
                self.screen.next_page()
                if self.screen.history.position == before:
                    break
        data = None
        if k in ARROWS:
            app_mode = (1 << 5) in self.screen.mode or getattr(pyte.modes, 'DECCKM', -1) in self.screen.mode
            if ctrl or alt or shift:
                m = 1 + (shift * 1) + (alt * 2) + (ctrl * 4)
                data = b'\x1b[1;%d%s' % (m, ARROWS[k])
            else:
                data = (b'\x1bO' if app_mode else b'\x1b[') + ARROWS[k]
        elif k in KEYS:
            data = KEYS[k]
            if alt:
                data = b'\x1b' + data
        elif ctrl and Qt.Key_A <= k <= Qt.Key_Z:
            data = bytes([k - Qt.Key_A + 1])
        elif ctrl and k in (Qt.Key_BracketLeft, Qt.Key_Backslash, Qt.Key_BracketRight, Qt.Key_Space, Qt.Key_2):
            data = {Qt.Key_BracketLeft: b'\x1b', Qt.Key_Backslash: b'\x1c', Qt.Key_BracketRight: b'\x1d',
                    Qt.Key_Space: b'\x00', Qt.Key_2: b'\x00'}[k]
        elif e.text():
            data = e.text().encode()
            if alt:
                data = b'\x1b' + data
        if data:
            self.write(data)

    def inputMethodEvent(self, e):
        if e.commitString():
            self.write(e.commitString().encode())


class TerminalApp(AppWindow):
    app_id = 'terminal'
    title = 'Terminal'
    keywords = ('shell', 'console', 'bash', 'command', 'ssh')
    needs = 'terminal'
    default_size = (820, 520)

    def __init__(self, desk, cwd=None, command=None, title=None):
        super().__init__(desk, title or self.title)
        self.stream = None
        self.pipe = _Pipe()
        self.view = TermView(self._send, self._resize)
        if desk.windows_look:   # PowerShell: single quotes, doubled inside
            self.view.quote_path = lambda p: "'%s'" % shown_path(desk, p).replace("'", "''")
        self.pipe.data.connect(self.view.feed)
        self.pipe.ended.connect(self._ended)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        menu_btn = QToolButton()
        menu_btn.setText('☰')
        menu_btn.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(menu_btn)
        m.addAction('Copy  (Ctrl+Shift+C)', self.view.copy)
        m.addAction('Paste  (Ctrl+Shift+V)', self.view.paste)
        m.addSeparator()
        m.addAction('New Window', lambda: desk.open_app('terminal'))
        menu_btn.setMenu(m)
        self.header.add_end(menu_btn)
        self.body.setStyleSheet('background: %s;' % BG)
        self.command = command
        cols, rows = 100, 30
        self.view.feed(b'Connecting to %s...\r\n' % desk.session.hc['name'].encode())
        tasks.run(lambda: self.session.api.open_terminal(cols, rows, cwd), self._opened, self)
        QTimer.singleShot(0, self.view.setFocus)

    def _opened(self, stream, err):
        if err:
            self.view.feed(('\r\n\x1b[31mCould not open a terminal: %s\x1b[0m\r\n' % getattr(err, 'message', err)).encode())
            self.view.ended = True
            return
        self.stream = stream
        self.view.screen.reset()
        cols, rows = self.view.grid_size()
        self.view.screen.resize(rows, cols)
        stream.resize(cols, rows)
        threading.Thread(target=self._reader, daemon=True).start()
        if self.command:
            stream.write(self.command.encode() + b'\r')

    def _reader(self):
        pipe = self.pipe
        while True:
            f = self.stream.read() if self.stream else None
            if f is None:
                pipe.ended.emit('')
                return
            kind, payload = f
            if kind == b'd':
                pipe.data.emit(payload)
            elif kind == b'x':
                pipe.ended.emit(payload.decode())
                return

    def _ended(self, code):
        if self.view.ended:
            return
        self.view.ended = True
        self.view.feed(('\r\n\x1b[2m[session ended%s — close this window or open a new one]\x1b[0m' %
                        (' with code ' + code if code and code != '0' else '')).encode())

    def _send(self, data):
        if self.stream and not self.view.ended:
            try:
                self.stream.write(data)
            except OSError:
                self._ended('')

    def _resize(self, cols, rows):
        if self.stream and not self.view.ended:
            try:
                self.stream.resize(cols, rows)
            except OSError:
                pass

    def on_closed(self):
        if self.stream:
            self.stream.close()
