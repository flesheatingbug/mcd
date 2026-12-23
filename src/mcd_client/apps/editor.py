"""Text Editor: edit a host file here; saving writes it back on the host."""
import posixpath

from PySide6.QtGui import QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout

from .. import tasks
from ..wm import AppWindow
from .common import button, row, tool


class EditorApp(AppWindow):
    app_id = 'editor'
    title = 'Text Editor'
    keywords = ('text', 'edit', 'nano', 'gedit', 'config', 'notepad')
    needs = 'files'
    default_size = (860, 600)

    def __init__(self, desk, path=None):
        super().__init__(desk)
        self.path = None
        self.saved_text = ''
        self.crlf, self.bom = desk.windows_look, False
        self.header.add_start(tool('Open…', self.open_dialog))
        self.save_btn = button('Save', self.save, 'suggested')
        self.header.add_end(self.save_btn)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.text = QPlainTextEdit()
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setTabStopDistance(self.text.fontMetrics().horizontalAdvance(' ') * 4)
        self.text.textChanged.connect(self._dirty)
        lay.addWidget(self.text, 1)
        self.state = QLabel()
        self.state.setObjectName('Muted')
        lay.addWidget(row(self.state, None, margins=(10, 3, 10, 3)))
        QShortcut(QKeySequence.Save, self, self.save)
        QShortcut(QKeySequence('Ctrl+O'), self, self.open_dialog)
        self.text.cursorPositionChanged.connect(self._pos)
        if path:
            self.load(path)
        else:
            self._dirty()

    def _pos(self):
        c = self.text.textCursor()
        self.state.setText('%s   Ln %d, Col %d' % (self.path or 'New file', c.blockNumber() + 1, c.positionInBlock() + 1))

    def dirty(self):
        return self.text.toPlainText() != self.saved_text

    def _dirty(self):
        name = posixpath.basename(self.path) if self.path else 'Untitled'
        self.set_title(('• ' if self.dirty() else '') + name)
        self.save_btn.setEnabled(self.dirty() or not self.path)

    def load(self, path):
        def got(data, err):
            if err:
                return self.error(err, 'Cannot open %s' % path)
            if b'\0' in data[:8192]:
                if QMessageBox.question(self, 'Not a text file', '%s looks like a binary file. Open it in a local app instead?' % path) == QMessageBox.Yes:
                    from .files import LocalEdits
                    LocalEdits.for_session(self.session).open(path, self.state.setText)
                return self.sub.close() if not self.path else None
            self.path = path
            self.bom = data[:3] == b'\xef\xbb\xbf'
            text = data.decode('utf-8-sig', errors='replace')
            self.crlf = '\r\n' in text   # Windows line ends: the editor works with \n, saving puts them back
            self.saved_text = text.replace('\r\n', '\n')
            self.text.setPlainText(self.saved_text)
            self._dirty()
            self._pos()
        self.state.setText('Loading %s…' % path)
        tasks.run(lambda: self.session.api.read_bytes(path), got, self)

    def open_dialog(self):
        p, ok = QInputDialog.getText(self, 'Open file on %s' % self.session.hc['name'], 'Path',
                                     text=self.path or (self.session.last_info or {}).get('home', '/') + '/')
        if ok and p.strip():
            if self.dirty() and not self.confirm('Discard changes?', 'Discard unsaved changes?', 'Discard', True):
                return
            self.load(p.strip())

    def save(self):
        if not self.path:
            p, ok = QInputDialog.getText(self, 'Save on %s' % self.session.hc['name'], 'Path',
                                         text=(self.session.last_info or {}).get('home', '/') + '/untitled.txt')
            if not ok or not p.strip():
                return
            self.path = p.strip()
        text = self.text.toPlainText()

        def done(_r, err):
            if err:
                return self.error(err, 'Could not save')
            self.saved_text = text
            self._dirty()
            self.state.setText('Saved %s' % self.path)
        data = (b'\xef\xbb\xbf' if self.bom else b'') + (text.replace('\n', '\r\n') if self.crlf else text).encode('utf-8')
        tasks.run(lambda: self.session.api.put_bytes(self.path, data), done, self)

    def can_close(self):
        if not self.dirty():
            return True
        r = QMessageBox.question(self, 'Unsaved changes', 'Save changes to %s before closing?' % (self.path or 'this file'),
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            self.save()
            return False
        return r == QMessageBox.Discard
