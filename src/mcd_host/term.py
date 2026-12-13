"""Terminal: a real shell on a PTY on the host. Only text crosses the wire.

Wire format after the HTTP upgrade, both directions: 1 byte type, 4 byte big-endian length, payload.
  d = terminal data, r = resize ("cols,rows"), x = exited (payload is the exit code)
"""
import fcntl
import os
import pwd
import select
import signal
import struct
import subprocess
import termios


def frame(kind, payload):
    return kind + struct.pack('>I', len(payload)) + payload


class FrameReader:
    def __init__(self):
        self.buf = b''

    def feed(self, data):
        self.buf += data
        out = []
        while len(self.buf) >= 5:
            n = struct.unpack('>I', self.buf[1:5])[0]
            if len(self.buf) < 5 + n:
                break
            out.append((self.buf[:1], self.buf[5:5 + n]))
            self.buf = self.buf[5 + n:]
        return out


def _setsize(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


def _child_setup():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def session(sock, cols=80, rows=24, cwd=None, account=None):
    pw = pwd.getpwnam(account) if account else pwd.getpwuid(os.geteuid())
    as_other = pw.pw_uid != os.geteuid()
    shell = pw.pw_shell if pw.pw_shell and os.path.exists(pw.pw_shell) and 'nologin' not in pw.pw_shell else '/bin/bash'
    master, slave = os.openpty()
    _setsize(slave, cols, rows)
    if as_other:
        try:
            os.fchown(slave, pw.pw_uid, -1)
        except OSError:
            pass
    env = {'TERM': 'xterm-256color', 'COLORTERM': 'truecolor', 'HOME': pw.pw_dir, 'USER': pw.pw_name, 'LOGNAME': pw.pw_name,
           'SHELL': shell, 'PATH': os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin'), 'LANG': os.environ.get('LANG', 'C.UTF-8')}
    start = cwd if cwd and os.path.isdir(cwd) else pw.pw_dir
    extra = dict(user=pw.pw_uid, group=pw.pw_gid, extra_groups=os.getgrouplist(pw.pw_name, pw.pw_gid)) if as_other else {}
    if as_other and not os.access(start, os.X_OK):
        start = pw.pw_dir if os.path.isdir(pw.pw_dir) else '/'
    proc = subprocess.Popen([shell, '-l'], stdin=slave, stdout=slave, stderr=slave, cwd=start, env=env,
                            preexec_fn=_child_setup, close_fds=True, **extra)
    os.close(slave)
    reader = FrameReader()
    try:
        while True:
            pending = getattr(sock, 'pending', lambda: 0)()
            r = [sock] if pending else select.select([sock, master], [], [], 60)[0]
            if master in r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b''
                if not data:
                    break
                sock.sendall(frame(b'd', data))
            if sock in r:
                data = sock.recv(65536)
                if not data:
                    break
                while getattr(sock, 'pending', lambda: 0)():
                    data += sock.recv(65536)
                for kind, payload in reader.feed(data):
                    if kind == b'd':
                        os.write(master, payload)
                    elif kind == b'r':
                        try:
                            c, rr = (int(x) for x in payload.decode().split(','))
                            _setsize(master, max(2, c), max(2, rr))
                            os.killpg(proc.pid, signal.SIGWINCH)
                        except (ValueError, OSError):
                            pass
    except OSError:
        pass
    finally:
        try:
            os.killpg(proc.pid, signal.SIGHUP)
        except OSError:
            pass
        try:
            code = proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            code = proc.wait()
        os.close(master)
        try:
            sock.sendall(frame(b'x', str(code).encode()))
        except OSError:
            pass
