"""Run host calls off the GUI thread and deliver results back on it."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

try:
    from shiboken6 import isValid
except ImportError:  # pragma: no cover
    def isValid(o):
        return True

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix='mcd')


class _Bridge(QObject):
    done = Signal(object)


_bridge = None


def _deliver(item):
    cb, owner, res, err = item
    if owner is not None and not isValid(owner):
        return
    cb(res, err)


def run(fn, cb=None, owner=None):
    """fn() runs in a worker thread; cb(result, error) runs on the GUI thread (skipped if owner was deleted)."""
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
        _bridge.done.connect(_deliver)

    def work():
        try:
            r, e = fn(), None
        except Exception as ex:  # noqa: BLE001 - handed to the callback
            r, e = None, ex
        if cb:
            _bridge.done.emit((cb, owner, r, e))
    _pool.submit(work)
