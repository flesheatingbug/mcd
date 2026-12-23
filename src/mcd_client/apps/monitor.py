"""System Monitor: processes, resource graphs and file systems, from data the host sends."""
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QLabel, QLineEdit, QProgressBar, QTabWidget, QVBoxLayout, QWidget

from .. import theme
from ..wm import AppWindow
from .common import Item, Table, button, row, tool


class Graph(QWidget):
    def __init__(self, color, maxv=100.0):
        super().__init__()
        self.color = QColor(color)
        self.maxv = maxv
        self.data = deque([0.0] * 60, maxlen=60)
        self.setMinimumHeight(140)

    def push(self, v):
        self.data.append(v)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor('#deddda'), 1))
        p.setBrush(QColor('#ffffff'))
        p.drawRoundedRect(r, 8, 8)
        for i in range(1, 4):
            y = r.top() + r.height() * i / 4
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        n = len(self.data)
        path = QPainterPath()
        for i, v in enumerate(self.data):
            x = r.left() + r.width() * i / (n - 1)
            y = r.bottom() - r.height() * min(1.0, v / self.maxv if self.maxv else 0)
            path.lineTo(x, y) if i else path.moveTo(x, y)
        fill = QPainterPath(path)
        fill.lineTo(r.right(), r.bottom())
        fill.lineTo(r.left(), r.bottom())
        c = QColor(self.color)
        c.setAlpha(50)
        p.fillPath(fill, c)
        p.setPen(QPen(self.color, 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


class MonitorApp(AppWindow):
    app_id = 'monitor'
    title = 'System Monitor'
    keywords = ('process', 'task', 'cpu', 'memory', 'ram', 'disk', 'kill', 'top', 'system monitor')
    needs = 'processes'
    single = True
    default_size = (1000, 640)

    def __init__(self, desk):
        super().__init__(desk)
        self.header.add_start(tool('↻', self.refresh, 'Refresh'))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter processes')
        self.filter.setFixedWidth(200)
        self.filter.textChanged.connect(self.render)
        self.header.add_end(self.filter)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        # processes
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        self.pt = Table(['Process Name', 'User', '% CPU', 'Memory', 'ID', 'Command'], stretch=5)
        self.pt.setColumnWidth(0, 200)
        self.pt.setColumnWidth(1, 100)
        self.pt.setColumnWidth(2, 70)
        self.pt.setColumnWidth(3, 90)
        self.pt.setColumnWidth(4, 70)
        self.pt.sortItems(2, Qt.DescendingOrder)
        pl.addWidget(self.pt, 1)
        self.summary = QLabel()
        self.summary.setObjectName('Muted')
        pl.addWidget(row(self.summary, None, button('Stop', lambda: self.signal('stop')),
                         button('Continue', lambda: self.signal('cont')),
                         button('End Process', lambda: self.signal('term')),
                         button('Kill Process', lambda: self.signal('kill'), 'destructive')))
        self.tabs.addTab(pw, 'Processes')
        # resources
        rw = QWidget()
        rl = QVBoxLayout(rw)
        rl.setContentsMargins(16, 12, 16, 12)
        self.cpu_label = QLabel('CPU')
        self.cpu_graph = Graph('#3584e4')
        self.mem_label = QLabel('Memory')
        self.mem_graph = Graph('#9141ac')
        for w in (self.cpu_label, self.cpu_graph, self.mem_label, self.mem_graph):
            rl.addWidget(w)
        rl.addStretch(1)
        self.tabs.addTab(rw, 'Resources')
        # file systems
        fw = QWidget()
        self.fs_grid = QGridLayout(fw)
        self.fs_grid.setContentsMargins(16, 12, 16, 12)
        self.tabs.addTab(fw, 'File Systems')
        self.procs = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2500)
        self.refresh()
        self.render_fs(self.session.last_info or {})
        self.session.info.connect(self.render_fs)

    def refresh(self):
        def got(res, err):
            if err:
                return self.summary.setText(getattr(err, 'message', str(err)))
            self.procs = res['processes']
            mem, cpu = res['memory'], res['cpu']
            used = mem['total'] - mem['available']
            total_cpu = sum(p['cpu'] for p in self.procs) / max(1, cpu['cores'] or 1)
            self.cpu_graph.push(min(100.0, total_cpu))
            self.cpu_label.setText('<b>CPU</b>  %.0f%%  ·  %s  ·  %d cores  ·  load %.2f %.2f %.2f' % (
                total_cpu, cpu['model'], cpu['cores'], *cpu['load']))
            self.mem_graph.maxv = mem['total'] or 1
            self.mem_graph.push(used)
            self.mem_label.setText('<b>Memory</b>  %s of %s (%.0f%%)  ·  swap %s of %s' % (
                theme.human(used), theme.human(mem['total']), 100.0 * used / max(1, mem['total']),
                theme.human(mem['swap_total'] - mem['swap_free']), theme.human(mem['swap_total'])))
            self.render()
        self.session.get('/api/processes', got, owner=self)

    def render(self):
        f = self.filter.text().strip().lower()
        rows = []
        for p in self.procs:
            if f and f not in (p['name'] + ' ' + p['cmd'] + ' ' + p['user']).lower() and f != str(p['pid']):
                continue
            rows.append((p, [Item(p['name']), Item(p['user']), Item('%.1f' % p['cpu'], p['cpu']),
                             Item(theme.human(p['rss']), p['rss']), Item(p['pid'], p['pid']), Item(p['cmd'])]))
        self.pt.fill(rows, keep_key=lambda d: d['pid'])
        self.summary.setText('%d processes' % len(self.procs))

    def signal(self, sig):
        sel = self.pt.selected_data()
        if not sel:
            return
        if sig in ('kill', 'term') and not self.confirm(
                'End process?', '%s %s on %s?' % ('Kill' if sig == 'kill' else 'End',
                                                ', '.join('%s (%d)' % (p['name'], p['pid']) for p in sel[:5]), self.session.hc['name']),
                'Kill' if sig == 'kill' else 'End Process', destructive=True):
            return
        for p in sel:
            self.session.post('/api/processes/signal', {'pid': p['pid'], 'signal': sig},
                              lambda r, e: self.error(e) if e else None, self)
        QTimer.singleShot(600, self.refresh)

    def render_fs(self, info):
        while self.fs_grid.count():
            it = self.fs_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, d in enumerate(info.get('disks', [])):
            used = d['total'] - d['free']
            name = QLabel('<b>%s</b><br><span style="color:#77767b">%s · %s</span>' % (d['mount'], d['device'], d['fs']))
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(int(1000 * used / max(1, d['total'])))
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            size = QLabel('%s free of %s' % (theme.human(d['free']), theme.human(d['total'])))
            self.fs_grid.addWidget(name, i, 0)
            self.fs_grid.addWidget(bar, i, 1)
            self.fs_grid.addWidget(size, i, 2)
        self.fs_grid.setColumnStretch(1, 1)
        self.fs_grid.setRowStretch(len(info.get('disks', [])), 1)
