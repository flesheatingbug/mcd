"""`mcd host` command line: serve, pair, clients, allow, revoke, fingerprint, status.

Without root, pair/clients/allow/revoke ask the running agent over its local control
socket (allowed for admins), so a desktop user does not need sudo."""
import argparse
import logging
import os
import sys
import time

from . import __version__
from .osapi import WINDOWS, service
from .util import hostname


def default_state_dir():
    if os.environ.get('MCD_STATE_DIR'):
        return os.environ['MCD_STATE_DIR']
    if WINDOWS:
        return service.state_dir()
    if os.path.isdir('/var/lib/mcd-host') or os.geteuid() == 0:
        return '/var/lib/mcd-host'
    return os.path.expanduser('~/.local/share/mcd-host')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='mcd host', description='Mirror Clone Desktop host agent')
    ap.add_argument('--state-dir', default=default_state_dir(), help='database and TLS certificate (default %(default)s)')
    ap.add_argument('--version', action='version', version='mcd ' + __version__)
    sub = ap.add_subparsers(dest='cmd')
    s = sub.add_parser('serve', help='run the agent')
    s.add_argument('--listen', default=os.environ.get('MCD_LISTEN', '0.0.0.0:7420'), help='address:port (default %(default)s)')
    p = sub.add_parser('pair', help='make a one-time code to pair a client')
    p.add_argument('--minutes', type=int, default=10)
    p.add_argument('--as', dest='accounts', default=None,
                   help='accounts the device may act as, comma separated (default: the install user and root; "*" = any)')
    p.add_argument('--no-root', action='store_true', help='do not let the device act as root')
    p.add_argument('--no-qr', action='store_true', help='do not print the QR code')
    sub.add_parser('clients', help='list paired clients')
    al = sub.add_parser('allow', help='set which accounts a paired client may act as')
    al.add_argument('id', type=int)
    al.add_argument('accounts', help='comma separated, e.g. tomas,root  ("*" = any account)')
    r = sub.add_parser('revoke', help='remove a paired client')
    r.add_argument('id', type=int)
    sub.add_parser('fingerprint', help='show the TLS certificate fingerprint clients should see')
    sub.add_parser('status', help='is hosting on, where it listens, how many devices')
    a = ap.parse_args(argv)

    if a.cmd == 'status':
        return service.cli(['status'])
    if a.cmd in ('pair', 'clients', 'allow', 'revoke') and not os.access(a.state_dir, os.W_OK):
        return via_control(a)

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s' if sys.stderr.isatty() else '%(levelname)s %(message)s')
    from . import server
    from .store import Store

    if a.cmd == 'serve':
        if WINDOWS and not service.prepare_serve(a.state_dir):
            return 0   # hosting is switched off
        host, _, port = a.listen.rpartition(':')
        server.serve(a.state_dir, host.strip('[]'), int(port))
    elif a.cmd == 'pair':
        from .osapi import accounts
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        acc = a.accounts or accounts.default_grant(root=not a.no_root)
        code = st.new_pair_code(a.minutes, acc)
        cert, _ = server.ensure_cert(a.state_dir)
        print('Pairing code: %s %s   (valid %d minutes, one use)' % (code[:3], code[3:], a.minutes))
        print('The device may act as: %s%s' % (acc.replace('*', 'any account'),
                                               '' if 'root' in acc or '*' in acc else '   (add --as %s,root to allow root)' % acc))
        print('Host: %s' % hostname())
        print('The client must show this certificate fingerprint:')
        print('  ' + server.fingerprint(cert))
        show_qr(a, os.environ.get('MCD_LISTEN', '0.0.0.0:7420'), server.fingerprint(cert), code, hostname())
    elif a.cmd == 'clients':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        rows = st.list_clients()
        if not rows:
            print('No paired clients.')
        for c in rows:
            seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c['last_seen'] else 'never'
            print('%3d  %-26s as %-18s last seen %s from %s' % (c['id'], c['name'], (c['accounts'] or '*').replace('*', 'any'),
                                                              seen, c['last_addr'] or '-'))
    elif a.cmd == 'allow':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        acc = ','.join(x.strip() for x in a.accounts.split(',') if x.strip())
        print('Done. Client %d may act as %s.' % (a.id, acc) if st.set_accounts(a.id, acc) else 'No client with that id.')
    elif a.cmd == 'revoke':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        print('Removed.' if st.revoke(a.id) else 'No client with that id.')
    elif a.cmd == 'fingerprint':
        cert, _ = server.ensure_cert(a.state_dir)
        print(server.fingerprint(cert))
    else:
        ap.print_help()


def show_qr(a, listen, fp, code, name):
    """The same pairing as an mcd://host link and QR code (scan with the Android app, paste in the desktop app)."""
    if getattr(a, 'no_qr', False):
        return
    from . import links, qr
    addr = links.host_address(listen)
    link = links.host_link(addr, fp, code, name)
    print()
    if sys.stdout.isatty():
        try:
            print(qr.terminal(link, color=not os.environ.get('NO_COLOR')))
        except ValueError:
            pass
    print('Scan with the Android app, or paste this link in the desktop app (Add Host → Paste an mcd:// link):')
    print('  ' + link)


def via_control(a):
    from . import control
    from .util import ApiError
    try:
        if a.cmd == 'pair':
            acc = a.accounts or (None if not a.no_root else os.environ.get('USER', ''))
            r = control.call('pair', minutes=a.minutes, accounts=acc)
            print('Pairing code: %s %s   (valid %d minutes, one use)' % (r['code'][:3], r['code'][3:], r['minutes']))
            print('The device may act as: %s' % r['accounts'].replace('*', 'any account'))
            print('Host: %s   listening on %s' % (r['host'], r['listen']))
            print('The client must show this certificate fingerprint:')
            print('  ' + r['fingerprint'])
            show_qr(a, r['listen'], r['fingerprint'], r['code'], r['host'])
        elif a.cmd == 'clients':
            rows = control.call('clients')['clients']
            if not rows:
                print('No paired clients.')
            for c in rows:
                seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c['last_seen'] else 'never'
                print('%3d  %-26s as %-18s last seen %s' % (c['id'], c['name'], (c['accounts'] or '*').replace('*', 'any'), seen))
        elif a.cmd == 'allow':
            print('Done.' if control.call('allow', id=a.id, accounts=a.accounts)['ok'] else 'No client with that id.')
        elif a.cmd == 'revoke':
            print('Removed.' if control.call('revoke', id=a.id)['ok'] else 'No client with that id.')
    except ApiError as e:
        print(e.message, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    main()
