"""mcd-host command line: serve, pair, clients, revoke, fingerprint."""
import argparse
import logging
import os
import sys
import time

from . import __version__


def default_state_dir():
    if os.environ.get('MCD_STATE_DIR'):
        return os.environ['MCD_STATE_DIR']
    if os.path.isdir('/var/lib/mcd-host') or os.geteuid() == 0:
        return '/var/lib/mcd-host'
    return os.path.expanduser('~/.local/share/mcd-host')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='mcd-host', description='Mirror Clone Desktop host agent')
    ap.add_argument('--state-dir', default=default_state_dir(), help='database and TLS certificate (default %(default)s)')
    ap.add_argument('--version', action='version', version='mcd-host ' + __version__)
    sub = ap.add_subparsers(dest='cmd')
    s = sub.add_parser('serve', help='run the agent')
    s.add_argument('--listen', default=os.environ.get('MCD_LISTEN', '0.0.0.0:7420'), help='address:port (default %(default)s)')
    p = sub.add_parser('pair', help='make a one-time code to pair a client')
    p.add_argument('--minutes', type=int, default=10)
    sub.add_parser('clients', help='list paired clients')
    r = sub.add_parser('revoke', help='remove a paired client')
    r.add_argument('id', type=int)
    sub.add_parser('fingerprint', help='show the TLS certificate fingerprint clients should see')
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s' if sys.stderr.isatty() else '%(levelname)s %(message)s')
    from . import server
    from .store import Store

    if a.cmd == 'serve':
        host, _, port = a.listen.rpartition(':')
        server.serve(a.state_dir, host.strip('[]'), int(port))
    elif a.cmd == 'pair':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        code = st.new_pair_code(a.minutes)
        cert, _ = server.ensure_cert(a.state_dir)
        print('Pairing code: %s %s   (valid %d minutes, one use)' % (code[:3], code[3:], a.minutes))
        print('Host: %s' % os.uname().nodename)
        print('The client must show this certificate fingerprint:')
        print('  ' + server.fingerprint(cert))
    elif a.cmd == 'clients':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        rows = st.list_clients()
        if not rows:
            print('No paired clients.')
        for c in rows:
            seen = time.strftime('%Y-%m-%d %H:%M', time.localtime(c['last_seen'])) if c['last_seen'] else 'never'
            print('%3d  %-30s last seen %s from %s' % (c['id'], c['name'], seen, c['last_addr'] or '-'))
    elif a.cmd == 'revoke':
        st = Store(os.path.join(a.state_dir, 'mcd-host.db'))
        print('Removed.' if st.revoke(a.id) else 'No client with that id.')
    elif a.cmd == 'fingerprint':
        cert, _ = server.ensure_cert(a.state_dir)
        print(server.fingerprint(cert))
    else:
        ap.print_help()


if __name__ == '__main__':
    main()
