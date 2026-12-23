"""The parts of the host agent that differ per operating system, picked once here.

Linux uses the modules next to this file; Windows uses the ones in win/, which offer the same functions."""
import sys

WINDOWS = sys.platform == 'win32'

if WINDOWS:
    from .win import accounts, packages, procs, service, services, sysinfo, term
    worker = None   # a Windows host acts as one account, the one it runs as
else:
    from . import accounts, packages, procs, service, services, sysinfo, term, worker

__all__ = ['WINDOWS', 'accounts', 'packages', 'procs', 'service', 'services', 'sysinfo', 'term', 'worker']
