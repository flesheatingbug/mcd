"""Mirror Clone Desktop client: draws a native desktop for a host from data its agent sends. No screen streaming."""
try:
    from mcd_host import __version__  # one program: the client and the host share a version
except ImportError:  # pragma: no cover - client copied on its own
    __version__ = '0.3.0'
