"""Mirror Clone Desktop host agent.

Describes this machine (OS, files, Docker, services, processes, packages, a terminal) over a
small HTTPS JSON API. Nothing here captures or streams the screen: clients draw their own desktop
from this data and act on the host through the same API.
"""
__version__ = '0.2.0'
PROTOCOL = 1
