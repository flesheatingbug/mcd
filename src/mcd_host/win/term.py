"""Terminal: PowerShell in a Windows pseudo console (ConPTY). Only text crosses the wire, in the same frames as term.py."""
import ctypes
import os
import queue
import select
import shutil
import socket
import subprocess
import threading
from ctypes import wintypes

from ..frames import FrameReader, frame
from ..util import ApiError

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
HPCON = wintypes.HANDLE


class _StartupInfo(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('lpReserved', wintypes.LPWSTR), ('lpDesktop', wintypes.LPWSTR), ('lpTitle', wintypes.LPWSTR),
                ('dwX', wintypes.DWORD), ('dwY', wintypes.DWORD), ('dwXSize', wintypes.DWORD), ('dwYSize', wintypes.DWORD),
                ('dwXCountChars', wintypes.DWORD), ('dwYCountChars', wintypes.DWORD), ('dwFillAttribute', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('wShowWindow', wintypes.WORD), ('cbReserved2', wintypes.WORD), ('lpReserved2', wintypes.LPVOID),
                ('hStdInput', wintypes.HANDLE), ('hStdOutput', wintypes.HANDLE), ('hStdError', wintypes.HANDLE)]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [('StartupInfo', _StartupInfo), ('lpAttributeList', wintypes.LPVOID)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE), ('dwProcessId', wintypes.DWORD), ('dwThreadId', wintypes.DWORD)]


def _proto(name, res, *args):
    try:
        f = getattr(k32, name)
    except AttributeError:   # ConPTY needs Windows 10 1809
        return None
    f.restype, f.argtypes = res, args
    return f


_P = ctypes.POINTER
_CreatePseudoConsole = _proto('CreatePseudoConsole', ctypes.c_long, wintypes._COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, _P(HPCON))
_ResizePseudoConsole = _proto('ResizePseudoConsole', ctypes.c_long, HPCON, wintypes._COORD)
_ClosePseudoConsole = _proto('ClosePseudoConsole', None, HPCON)
_CreatePipe = _proto('CreatePipe', wintypes.BOOL, _P(wintypes.HANDLE), _P(wintypes.HANDLE), wintypes.LPVOID, wintypes.DWORD)
_InitAttrs = _proto('InitializeProcThreadAttributeList', wintypes.BOOL, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, _P(ctypes.c_size_t))
_UpdateAttr = _proto('UpdateProcThreadAttribute', wintypes.BOOL, wintypes.LPVOID, wintypes.DWORD, ctypes.c_size_t, wintypes.LPVOID,
                     ctypes.c_size_t, wintypes.LPVOID, wintypes.LPVOID)
_CreateProcess = _proto('CreateProcessW', wintypes.BOOL, wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.LPVOID, wintypes.LPVOID, wintypes.BOOL,
                        wintypes.DWORD, wintypes.LPVOID, wintypes.LPCWSTR, wintypes.LPVOID, _P(_ProcessInfo))
_ReadFile = _proto('ReadFile', wintypes.BOOL, wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, _P(wintypes.DWORD), wintypes.LPVOID)
_WriteFile = _proto('WriteFile', wintypes.BOOL, wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD, _P(wintypes.DWORD), wintypes.LPVOID)
_Wait = _proto('WaitForSingleObject', wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD)
_ExitCode = _proto('GetExitCodeProcess', wintypes.BOOL, wintypes.HANDLE, _P(wintypes.DWORD))
_Terminate = _proto('TerminateProcess', wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
_CloseHandle = _proto('CloseHandle', wintypes.BOOL, wintypes.HANDLE)


def _check(ok):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def shell():
    for name in ('pwsh.exe', 'powershell.exe', 'cmd.exe'):
        p = shutil.which(name)
        if p:
            return [p, '-NoLogo'] if name != 'cmd.exe' else [p]
    raise ApiError(500, 'No shell was found on this PC.')


def _environment():
    """The account's environment without what only the packaged app needs."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('_PYI', '_MEI', 'MCD_', 'QT_'))}
    return ctypes.create_unicode_buffer('\0'.join('%s=%s' % kv for kv in sorted(env.items(), key=lambda kv: kv[0].upper())) + '\0')


class ConPty:
    """One program attached to a pseudo console."""

    def __init__(self, cmd, cwd, cols, rows):
        if not _CreatePseudoConsole:
            raise ApiError(400, 'The terminal needs Windows 10 version 1809 or newer.')
        self.pc, self.lock = HPCON(), threading.Lock()
        in_r, self.inp, self.out, out_w = (wintypes.HANDLE() for _ in range(4))
        _check(_CreatePipe(ctypes.byref(in_r), ctypes.byref(self.inp), None, 0))
        _check(_CreatePipe(ctypes.byref(self.out), ctypes.byref(out_w), None, 0))
        hr = _CreatePseudoConsole(wintypes._COORD(cols, rows), in_r, out_w, 0, ctypes.byref(self.pc))
        _CloseHandle(in_r)
        _CloseHandle(out_w)
        if hr:
            raise ctypes.WinError(hr & 0xFFFF)
        size = ctypes.c_size_t()
        _InitAttrs(None, 1, 0, ctypes.byref(size))
        attrs = ctypes.create_string_buffer(size.value)
        _check(_InitAttrs(attrs, 1, 0, ctypes.byref(size)))
        _check(_UpdateAttr(attrs, 0, 0x00020016, self.pc, ctypes.sizeof(HPCON), None, None))   # PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE
        si = _StartupInfoEx()
        si.StartupInfo.cb = ctypes.sizeof(si)
        si.StartupInfo.dwFlags = 0x100   # STARTF_USESTDHANDLES with none, or the shell could write to our own log instead
        si.lpAttributeList = ctypes.cast(attrs, wintypes.LPVOID)
        pi = _ProcessInfo()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        # EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT
        if not _CreateProcess(None, line, None, None, False, 0x00080000 | 0x00000400, _environment(), cwd, ctypes.byref(si), ctypes.byref(pi)):
            err = ctypes.WinError(ctypes.get_last_error())
            _ClosePseudoConsole(self.pc)
            _CloseHandle(self.inp)
            _CloseHandle(self.out)
            raise err
        _CloseHandle(pi.hThread)
        self.process = pi.hProcess

    def read(self):
        buf, n = ctypes.create_string_buffer(65536), wintypes.DWORD()
        return buf.raw[:n.value] if _ReadFile(self.out, buf, 65536, ctypes.byref(n), None) else b''

    def write(self, data):
        n = wintypes.DWORD()
        while data:
            _check(_WriteFile(self.inp, data, len(data), ctypes.byref(n), None))
            data = data[n.value:]

    def resize(self, cols, rows):
        with self.lock:
            if self.pc:
                _ResizePseudoConsole(self.pc, wintypes._COORD(cols, rows))

    def hang_up(self):
        """Closes the console: its programs end and read() reaches the end. Someone must keep reading meanwhile."""
        with self.lock:
            pc, self.pc = self.pc, None
        if pc:
            _ClosePseudoConsole(pc)

    def wait(self, ms=0xFFFFFFFF):
        """The exit code, or None when it is still running after ms."""
        if _Wait(self.process, ms) != 0:
            return None
        code = wintypes.DWORD()
        _ExitCode(self.process, ctypes.byref(code))
        return code.value

    def close(self):
        if self.wait(3000) is None:
            _Terminate(self.process, 1)
        for h in (self.inp, self.out, self.process):
            _CloseHandle(h)


def _size(cols, rows):
    return max(2, min(int(cols), 1000)), max(2, min(int(rows), 1000))


def session(sock, cols=80, rows=24, cwd=None, account=None):
    from . import paths
    start = os.path.expanduser('~')
    if cwd:
        try:
            p = paths.to_native(cwd)
            start = p if p != paths.ROOT and os.path.isdir(p) else start
        except ApiError:
            pass
    try:
        pty = ConPty(shell(), start, *_size(cols, rows))
    except (ApiError, OSError) as e:
        sock.sendall(frame(b'd', ('Could not start a shell: %s\r\n' % getattr(e, 'message', e)).encode()) + frame(b'x', b'1'))
        return
    # Pipes cannot be waited on together with a socket on Windows. A thread reads the console and rings a socket
    # pair, so that only this thread touches the TLS connection.
    out, (bell, ring) = queue.SimpleQueue(), socket.socketpair()

    def reader():
        while True:
            data = pty.read()
            out.put(data)
            try:
                ring.send(b'.')
            except OSError:
                pass   # the session is over; keep draining so hang_up() can finish
            if not data:
                return

    def waiter():
        pty.wait()
        pty.hang_up()   # the console outlives its shell until it is closed

    threads = [threading.Thread(target=f, daemon=True) for f in (reader, waiter)]
    for t in threads:
        t.start()
    frames, ended = FrameReader(), False
    try:
        while not ended:
            ready = [sock] if sock.pending() else select.select([sock, bell], [], [], 60)[0]
            if bell in ready:
                bell.recv(4096)
                while not out.empty():
                    data = out.get()
                    if not data:
                        ended = True
                        break
                    sock.sendall(frame(b'd', data))
            if sock in ready:
                data = sock.recv(65536)
                if not data:
                    break
                for kind, payload in frames.feed(data):
                    if kind == b'd':
                        pty.write(payload)
                    elif kind == b'r':
                        try:
                            pty.resize(*_size(*payload.decode().split(',')))
                        except (ValueError, TypeError):
                            pass
    except OSError:
        pass
    finally:
        pty.hang_up()
        threads[0].join(10)
        code = pty.wait(3000)
        pty.close()
        bell.close()
        ring.close()
        try:
            sock.sendall(frame(b'x', str(code if code is not None else 1).encode()))
        except OSError:
            pass
