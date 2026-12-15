"""mcd:// links in the desktop app: show them as QR codes, and open a pasted one.

The Android app scans these codes with the camera; a computer has no camera, so here the person
pastes the link that sits under every QR code (relay dashboard, `mcd host pair`, the terminal
menu, another app). What a link does is the same as on Android (see relay/app/qrlink.py):
  host  pair one host (directly, or through a relay this app is signed in to)
  pair  sign this app in to a relay with a one-time code
  link  let another device in to a relay this app is signed in to
"""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from . import net, tasks
from mcd_host import links, qr


def qr_pixmap(text, size=240):
    from PySide6.QtSvg import QSvgRenderer
    r = QSvgRenderer(QByteArray(qr.make_svg(text).encode()))
    pm = QPixmap(size, size)
    pm.fill(Qt.white)
    p = QPainter(pm)
    r.render(p)
    p.end()
    return pm


def qr_block(link, layout, caption):
    """Adds the QR code, a caption and the link with a Copy button to a layout."""
    pic = QLabel()
    pic.setAlignment(Qt.AlignCenter)
    try:
        pic.setPixmap(qr_pixmap(link))
    except ValueError:
        pic.setText('(link too long for a QR code)')
    layout.addWidget(pic)
    cap = QLabel(caption)
    cap.setWordWrap(True)
    cap.setAlignment(Qt.AlignCenter)
    cap.setStyleSheet('color: gray')
    layout.addWidget(cap)
    row = QHBoxLayout()
    field = QLineEdit(link)
    field.setReadOnly(True)
    field.setCursorPosition(0)
    copy = QPushButton('Copy link')
    copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(link), copy.setText('Copied')))
    row.addWidget(field, 1)
    row.addWidget(copy)
    layout.addLayout(row)
    return pic


def _fp(s):
    return (s or '').replace(':', '').lower()


class LinkDialog(QDialog):
    """Add Host → Paste an mcd:// link."""

    def __init__(self, cfg, parent=None, text=''):
        super().__init__(parent)
        self.cfg = cfg
        self.added = []          # hosts added
        self.joined = None       # relay signed in to
        self.setWindowTitle('Paste an mcd:// link')
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        intro = QLabel('Copy the link shown under a QR code (the relay\'s <i>Connect a device</i> or a host\'s '
                       '<i>Pair a device</i>, <b>mcd host pair</b> or the <b>mcd</b> menu on a server, or another app) '
                       'and paste it here.')
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText('mcd://…')
        self.text.setFixedHeight(70)
        self.text.setPlainText(text or self._from_clipboard())
        lay.addWidget(self.text)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.msg)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = self.buttons.addButton('Continue', QDialogButtonBox.AcceptRole)
        self.no = None
        self.buttons.accepted.connect(self.step)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.stage = 'read'
        self.text.textChanged.connect(self._reset)

    @staticmethod
    def _from_clipboard():
        t = (QGuiApplication.clipboard().text() or '').strip()
        return t if t.lower().startswith('mcd://') else ''

    def say(self, html, bad=False):
        self.msg.setText('<span style="color:%s">%s</span>' % ('#c01c28' if bad else 'palette(text)', html))

    def _reset(self):
        if self.stage != 'busy':
            self.stage = 'read'
            self.go.setText('Continue')
            self.go.setEnabled(True)
            self.msg.clear()

    def _relay_for(self, url):
        url = (url or '').rstrip('/')
        return next((r for r in self.cfg.relays if r['url'].rstrip('/') == url), None)

    def step(self):
        p = links.parse(self.text.toPlainText())
        if not p:
            return self.say('That is not an mcd:// link (it starts with mcd://host, mcd://pair or mcd://link).', True)
        kind, q = p
        getattr(self, 'do_' + kind)(q)

    def _run(self, fn, done, busy_text):
        self.stage = 'busy'
        self.go.setEnabled(False)
        self.say(busy_text)

        def fin(r, err):
            self.stage = 'confirm'
            self.go.setEnabled(True)
            if err:
                self.stage = 'read'
                return self.say(getattr(err, 'message', str(err)), True)
            done(r)
        tasks.run(fn, fin, self)

    # -- mcd://host: pair a host
    def do_host(self, q):
        relay_url = q.get('r')
        acct = self._relay_for(relay_url) if relay_url else None
        relay = {'url': acct['url'].rstrip('/'), 'key': acct['token']} if acct else None
        name = q.get('n') or q['a']
        if self.stage == 'read':
            how = ('through the relay %s' % relay['url']) if relay else \
                ('directly on this network (this app is not signed in to %s)' % relay_url if relay_url else 'directly on this network')

            def got(res):
                seen, hello = res
                if _fp(seen) != _fp(q['f']):
                    self.stage = 'read'
                    return self.say('The host answered with a different certificate than the link shows. Not pairing.', True)
                self.os_id = hello.get('os_id', 'linux')
                self.seen = seen
                self.say('Pair with <b>%s</b> (%s, %s) %s?<br>Certificate <tt>%s</tt> matches the link.'
                         % (name, q['a'], hello.get('os', ''), how, seen))
                self.go.setText('Pair')
            return self._run(lambda: net.probe(q['a'], relay), got, 'Contacting %s…' % q['a'])

        def paired(ep):
            self.added.append(self.cfg.add_host(name, ep, self.os_id))
            self.accept()
        self._run(lambda: net.pair(q['a'], self.seen, q['c'].replace(' ', ''), self.cfg.settings['client_name'], relay),
                  paired, 'Pairing…')

    # -- mcd://pair: join a relay
    def do_pair(self, q):
        url = net.relay_url(q['r'])
        if self.stage == 'read':
            self.stage = 'confirm'
            self.go.setText('Join')
            return self.say('Sign this app in to the relay <b>%s</b> with a one-time code? Afterwards you pick its hosts.' % url)

        def joined(r):
            self.joined = {'url': url, 'token': r['token'], 'username': r['user']['username']}
            self.cfg.relays = [x for x in self.cfg.relays if x['url'] != url] + [self.joined]
            self.cfg.save()
            self.accept()
        self._run(lambda: net.relay_pair(url, q['c'], self.cfg.settings['client_name']), joined, 'Joining %s…' % url)

    # -- mcd://link: approve another device
    def do_link(self, q):
        acct = self._relay_for(q['r'])
        if not acct:
            return self.say('Another device wants to join %s, but this app is not signed in to that relay, so it cannot '
                            'let anyone in. Sign in first (Add Host → From a relay).' % q['r'], True)
        if self.stage == 'read':
            def got(i):
                self.say('"%s"%s from %s wants to sign in to %s as <b>%s</b>.<br>Check that its screen shows the code '
                         '<b style="font-size:16pt">%s %s</b>' % (i.get('device'), ' (%s)' % i['platform'] if i.get('platform') else '',
                                                               i.get('ip'), acct['url'], acct['username'], q['k'][:3], q['k'][3:]))
                self.go.setText('Approve')
                if not self.no:
                    self.no = self.buttons.addButton('Deny', QDialogButtonBox.DestructiveRole)
                    self.no.clicked.connect(lambda: self._answer(q, acct, False))
            return self._run(lambda: net.relay_link_view(acct['url'], acct['token'], q['i'], q['k']), got, 'Asking the relay…')
        self._answer(q, acct, True)

    def _answer(self, q, acct, ok):
        self._run(lambda: net.relay_link_answer(acct['url'], acct['token'], q['i'], q['k'], ok),
                  lambda r: self.accept() if ok else self.reject(), 'Answering…')
