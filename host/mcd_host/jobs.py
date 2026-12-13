"""Long-running commands (package installs, upgrades) whose output the client can follow."""
import itertools
import os
import subprocess
import threading
import time

_jobs = {}
_ids = itertools.count(1)
_lock = threading.Lock()


class Job:
    def __init__(self, title, cmd, env=None):
        self.id = next(_ids)
        self.title = title
        self.cmd = cmd
        self.out = []
        self.code = None
        self.started = time.time()
        self.ended = None
        e = dict(os.environ, LC_ALL='C.UTF-8', **(env or {}))
        threading.Thread(target=self._run, args=(e,), daemon=True).start()

    def _run(self, env):
        try:
            p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=env, text=True, errors='replace')
            for line in p.stdout:
                self.out.append(line)
            self.code = p.wait()
        except OSError as e:
            self.out.append('%s\n' % e)
            self.code = 127
        self.ended = time.time()

    def view(self, since=0):
        return {'id': self.id, 'title': self.title, 'done': self.code is not None, 'code': self.code,
                'started': self.started, 'ended': self.ended, 'lines': len(self.out), 'text': ''.join(self.out[since:])}


def start(title, cmd, env=None):
    j = Job(title, cmd, env)
    with _lock:
        _jobs[j.id] = j
        for old in sorted(_jobs)[:-50]:
            del _jobs[old]
    return j.view()


def get(jid, since=0):
    j = _jobs.get(int(jid))
    return j.view(int(since)) if j else None


def listing():
    return [{k: v for k, v in j.view().items() if k != 'text'} for j in sorted(_jobs.values(), key=lambda j: -j.id)]
