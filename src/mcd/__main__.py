"""`mcd` command: the client by default, `mcd host ...` for the host agent.

The host side only needs the Python standard library, so a headless server
runs `mcd host serve` without Qt installed. The client imports Qt lazily.
"""
import sys

USAGE = """usage: mcd [--background] [--open HOST]     open the app (the terminal menu on a headless install)
       mcd menu                              menu in the terminal: pair with a QR code, devices, relay, updates
       mcd host {serve,pair,clients,allow,revoke,fingerprint,status} ...
       mcd hosting {on,off,status}           turn hosting this computer on or off
       mcd update [--check] [--auto on|off]  check for and install updates
       mcd --version"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    import os
    if os.environ.get('MCD_SMOKE_TEST'):
        from mcd_client import smoke
        return smoke.run(os.environ['MCD_SMOKE_TEST'])
    if argv[:1] in (['host'], ['serve']):
        from mcd_host.__main__ import main as host_main
        return host_main(argv[1:] if argv[0] == 'host' else argv) or 0
    if argv[:1] == ['update']:
        from mcd_host import update
        return update.cli(argv[1:])
    if argv[:1] == ['hosting']:
        from mcd_host.osapi import service
        return service.cli(argv[1:])
    if argv[:1] in (['menu'], ['cli']):
        from mcd_host import menu
        return menu.main(argv[1:])
    if argv[:1] in (['-h'], ['--help']):
        print(USAGE)
        return 0
    if argv[:1] == ['--version']:
        from mcd_host import __version__
        print('mcd ' + __version__)
        return 0
    try:
        from mcd_client.main import main as client_main
    except ImportError as e:
        if not argv and sys.stdin.isatty():  # headless install: the terminal menu is the app
            from mcd_host import menu
            return menu.main([])
        print('The app is not installed on this computer (%s).\n'
              'This looks like a headless install: use `mcd host ...` and `mcd hosting ...`,\n'
              'or install the app with: sudo ./install.sh --desktop\n\n%s' % (e, USAGE), file=sys.stderr)
        return 1
    return client_main(argv)


if __name__ == '__main__':
    sys.exit(main())
