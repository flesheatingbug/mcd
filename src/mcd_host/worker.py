"""A small helper process that runs as one account, so file operations get exactly that account's permissions.

The agent (root) starts one per account in use and talks to it over a Unix socket: one JSON line per request,
one JSON line per answer. To read or write file contents, the worker opens the file itself and hands the open
file descriptor back, so permissions are checked as that account while the agent streams the bytes.
"""
import json
import os
import pwd
import socket
import subprocess
import sys
import threading

from . import files
from .util import ApiError

OPS = {'list': files.listdir, 'stat': files.stat_path, 'mkdir': files.mkdir, 'rename': files.rename, 'copy': files.copy,
       'trash': files.trash, 'delete': files.delete, 'places': files.places}


def serve(sock):
    """Worker side (already running as the account)."""
    f = sock.makefile('rb')
    for line in f:
        try:
            req = json.loads(line)
            op, args = req['op'], req.get('args', [])
            fds = []
            if op == 'open_read':
                fh, size = files.open_read(args[0])
                fds, res = [fh.fileno()], {'size': size}
                keep = fh
            elif op == 'open_write':
                path = files.clean(args[0])
                tmp = path + '.mcd-part'
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
                fds, res, keep = [fd], {'tmp': tmp}, None
            elif op == 'finish_write':
                path, tmp, ok = files.clean(args[0]), args[1], args[2]
                if not ok:
                    os.unlink(tmp)
                    res = None
                else:
                    if os.path.exists(path):
                        import shutil
                        shutil.copymode(path, tmp)
                    os.replace(tmp, path)
                    res = files.entry(path)
            else:
                res = OPS[op](*args)
            out = json.dumps({'ok': True, 'result': res}).encode() + b'\n'
            if fds:
                socket.send_fds(sock, [out], fds)
                for fd in fds:
                    if op == 'open_write':
                        os.close(fd)
                if op == 'open_read':
                    keep.close()
            else:
                sock.sendall(out)
        except ApiError as e:
            sock.sendall(json.dumps({'ok': False, 'status': e.status, 'error': e.message}).encode() + b'\n')
        except OSError as e:
            err = files._oserr(e)
            sock.sendall(json.dumps({'ok': False, 'status': err.status, 'error': err.message}).encode() + b'\n')
        except Exception as e:  # noqa: BLE001
            sock.sendall(json.dumps({'ok': False, 'status': 500, 'error': str(e)}).encode() + b'\n')


def main():
    sock = socket.socket(fileno=int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    serve(sock)


class Worker:
    """Agent side: a worker process for one account."""

    def __init__(self, name):
        p = pwd.getpwnam(name)
        self.name = name
        self.lock = threading.Lock()
        mine, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        env = {'HOME': p.pw_dir, 'USER': name, 'LOGNAME': name, 'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
               'LANG': os.environ.get('LANG', 'C.UTF-8'),
               'PYTHONPATH': os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
               'XDG_DATA_HOME': os.path.join(p.pw_dir, '.local/share')}
        self.proc = subprocess.Popen([sys.executable, '-m', 'mcd_host.worker', 'serve', str(theirs.fileno())],
                                     pass_fds=[theirs.fileno()], user=p.pw_uid, group=p.pw_gid,
                                     extra_groups=os.getgrouplist(name, p.pw_gid), env=env, cwd=p.pw_dir if os.path.isdir(p.pw_dir) else '/',
                                     stdin=subprocess.DEVNULL)
        theirs.close()
        self.sock = mine
        self.buf = b''

    def alive(self):
        return self.proc.poll() is None

    def _readline(self):
        fds = []
        while b'\n' not in self.buf:
            msg, got, _flags, _addr = socket.recv_fds(self.sock, 65536, 4)
            if not msg:
                raise ApiError(500, 'The helper for %s stopped.' % self.name)
            self.buf += msg
            fds.extend(got)
        line, self.buf = self.buf.split(b'\n', 1)
        return json.loads(line), fds

    def call(self, op, *args):
        with self.lock:
            try:
                self.sock.sendall(json.dumps({'op': op, 'args': list(args)}).encode() + b'\n')
                res, fds = self._readline()
            except OSError as e:
                self.close()
                raise ApiError(500, 'The helper for %s failed: %s' % (self.name, e))
        if not res['ok']:
            for fd in fds:
                os.close(fd)
            raise ApiError(res['status'], res['error'])
        return (res['result'], fds) if op in ('open_read', 'open_write') else res['result']

    def close(self):
        try:
            self.sock.close()
            self.proc.terminate()
        except OSError:
            pass


_workers = {}
_wlock = threading.Lock()


def for_account(name):
    with _wlock:
        w = _workers.get(name)
        if w is None or not w.alive():
            w = _workers[name] = Worker(name)
        return w


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'serve':
        main()
