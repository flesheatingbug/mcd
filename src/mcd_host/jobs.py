"""Long-running commands (package installs, upgrades) whose output the client can follow."""
import itertools
import os
import subprocess
import threading
import time

from .util import NO_WINDOW

_jobs = {}
_ids = itertools.count(1)
_lock = threading.Lock()


class Job:
    def __init__(self, title, cmd, env=None, clean=None):
        self.id = next(_ids)
        self.title = title
        self.cmd = cmd       # one command, or a list of commands to run in turn
        self.clean = clean   # turns an output line into what to keep of it ('' = nothing)
        self.out = []
        self.code = None
        self.started = time.time()
        self.ended = None
        e = dict(os.environ, LC_ALL='C.UTF-8', **(env or {}))
        threading.Thread(target=self._run, args=(e,), daemon=True).start()

    def _run(self, env):
        code = 0
        for cmd in self.cmd if isinstance(self.cmd[0], list) else [self.cmd]:
            code = self._one(cmd, env) or code
        self.code = code
        self.ended = time.time()

    def _one(self, cmd, env):
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=env, text=True, errors='replace', encoding='utf-8', **NO_WINDOW)
            for line in p.stdout:
                line = self.clean(line) if self.clean else line
                if line:
                    self.out.append(line)
            return p.wait()
        except OSError as e:
            self.out.append('%s\n' % e)
            return 127

    def view(self, since=0):
        return {'id': self.id, 'title': self.title, 'done': self.code is not None, 'code': self.code,
                'started': self.started, 'ended': self.ended, 'lines': len(self.out), 'text': ''.join(self.out[since:])}


def start(title, cmd, env=None, clean=None):
    j = Job(title, cmd, env, clean)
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
