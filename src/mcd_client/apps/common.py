"""Shared widgets for the drawn apps."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..wm import AppWindow


def shown_path(desk, path):
    """A host path the way its OS writes it: /C:/Users is C:\\Users on a Windows host."""
    if not desk.windows_look or not path or path == '/':
        return path
    p = path[1:] if path[:1] == '/' and path[:2] != '//' else path
    return p.replace('/', '\\') + ('\\' if p.endswith(':') else '')


def button(text, fn, kind=None, tip=None):
    b = QPushButton(text)
    if kind:
        b.setProperty(kind, True)
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


def tool(text, fn, tip=None):
    b = QToolButton()
    b.setText(text)
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


class Item(QTableWidgetItem):
    """Table item that sorts by a raw value."""

    def __init__(self, text, key=None, color=None):
        super().__init__(str(text))
        self.key = key if key is not None else str(text).lower()
        if color:
            self.setForeground(QColor(color))

    def __lt__(self, other):
        try:
            return self.key < other.key
        except TypeError:
            return str(self.key) < str(other.key)


class Table(QTableWidget):
    def __init__(self, headers, stretch=0):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setSortingEnabled(True)
        self.setWordWrap(False)
        h = self.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setSectionResizeMode(stretch, QHeaderView.Stretch)
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sortItems(0, Qt.AscendingOrder)
        self.verticalHeader().setDefaultSectionSize(30)

    def fill(self, rows, keep_key=None):
        """rows: list of (data, [Item...]). Keeps the selection on the same data key when given."""
        sel = self.current_data()
        selkey = keep_key(sel) if (sel and keep_key) else None
        col, order = self.horizontalHeader().sortIndicatorSection(), self.horizontalHeader().sortIndicatorOrder()
        self.setSortingEnabled(False)
        self.setRowCount(len(rows))
        for r, (data, items) in enumerate(rows):
            for c, it in enumerate(items):
                if c == 0:
                    it.setData(Qt.UserRole, data)
                self.setItem(r, c, it)
        self.setSortingEnabled(True)
        self.sortItems(col, order)
        if selkey is not None:
            for r in range(self.rowCount()):
                d = self.item(r, 0).data(Qt.UserRole)
                if keep_key(d) == selkey:
                    self.selectRow(r)
                    break

    def current_data(self):
        r = self.currentRow()
        if r < 0 or not self.item(r, 0) or not self.selectionModel().isRowSelected(r, self.rootIndex()):
            return None
        return self.item(r, 0).data(Qt.UserRole)

    def selected_data(self):
        rows = sorted({i.row() for i in self.selectedIndexes()})
        return [self.item(r, 0).data(Qt.UserRole) for r in rows]


def mono_text(readonly=True):
    t = QPlainTextEdit()
    t.setReadOnly(readonly)
    t.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    t.setLineWrapMode(QPlainTextEdit.NoWrap)
    return t


class TextViewer(AppWindow):
    """Read-only text window with reload and filter (container logs, service journals, job output)."""
    app_id = 'logs'
    title = 'Logs'
    default_size = (900, 560)

    def __init__(self, desk, title, loader, follow=False):
        super().__init__(desk, title)
        self.loader = loader
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.text = mono_text()
        lay.addWidget(self.text)
        self.find = QLineEdit()
        self.find.setPlaceholderText('Find')
        self.find.setFixedWidth(180)
        self.find.returnPressed.connect(lambda: self.text.find(self.find.text()) or (self.text.moveCursor(self.text.textCursor().MoveOperation.Start), self.text.find(self.find.text())))
        self.header.add_end(self.find)
        self.header.add_start(tool('↻', self.reload, 'Reload'))
        self.reload()

    def set_text(self, t):
        sb = self.text.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 4
        self.text.setPlainText(t)
        if at_end:
            sb.setValue(sb.maximum())

    def reload(self):
        self.loader(self)


def row(*widgets, stretch_at=None, margins=(10, 8, 10, 8)):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(8)
    for i, x in enumerate(widgets):
        if x is None:
            lay.addStretch(1)
        else:
            lay.addWidget(x)
    return w
