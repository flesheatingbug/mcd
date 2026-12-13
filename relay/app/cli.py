"""Command line rescue: python -m app.cli list-users | reset-password NAME | disable-2fa NAME | make-admin NAME"""
import getpass
import os
import sys

from .store import Store


def main(argv):
    st = Store(os.path.join(os.environ.get('CONFIG_DIR', '/config'), 'relay.db'))
    if not argv or argv[0] == 'list-users':
        for u in st.users():
            print('%-24s %s%s%s' % (u['username'], 'admin ' if u['is_admin'] else '', '2FA ' if u['totp'] else '', 'off' if u['disabled'] else ''))
        return
    cmd, name = argv[0], argv[1] if len(argv) > 1 else ''
    u = st.user_by_name(name)
    if not u:
        sys.exit('No user called %s' % name)
    if cmd == 'reset-password':
        pw = getpass.getpass('New password for %s: ' % name)
        if len(pw) < 8:
            sys.exit('At least 8 characters.')
        st.set_password(u['id'], pw)
        st.end_sessions_of(u['id'])
    elif cmd == 'disable-2fa':
        st.x('UPDATE users SET totp_secret = NULL, totp_pending = NULL WHERE id = ?', (u['id'],))
        st.set_recovery(u['id'], [])
    elif cmd == 'make-admin':
        st.x('UPDATE users SET is_admin = 1, disabled = 0 WHERE id = ?', (u['id'],))
    else:
        sys.exit(__doc__)
    print('Done.')


if __name__ == '__main__':
    main(sys.argv[1:])
