# Mirror Clone Desktop (mcd)

Open a computer from another computer and get **its desktop, drawn natively on yours**: its files, terminal, Docker
containers, services, processes and packages, as if you were sitting at it.

**There is no screen or window streaming of any kind.** The host agent describes the machine as data over an API
(a folder listing, a container's state, a log, terminal text), and the client draws its own desktop in the style of
the host's OS from that data and acts on the host directly.

```
 CachyOS laptop                                          headless Debian server
 ┌────────────────────────┐   TLS (pinned cert)         ┌───────────────────────────┐
 │ mcd-client             │ ──────────────────────────▶ │ mcd-host  (systemd)       │
 │  tray icon, host list  │   JSON API + terminal text  │  files · docker · systemd │
 │  drawn Debian desktop  │                             │  processes · apt · PTY    │
 └───────────┬────────────┘                             └─────────────▲─────────────┘
             │  from outside your network (optional)                  │
             └──────▶  mcd-relay (Docker)  ── raw pipe, cannot read ──┘
```

| Part | Where | What |
|---|---|---|
| [`host/`](host) | the machine you open (Debian server first; Arch works too) | Python 3 stdlib agent, HTTPS on port 7420, systemd service |
| [`client/`](client) | the machine you sit at (CachyOS / KDE) | PySide6 (Qt 6) app with tray icon; draws the host's desktop |
| [`relay/`](relay) | Docker on the host's network | optional: users, passwords, 2FA, devices and hosts in a web dashboard, plus the tunnel for reaching hosts from anywhere (modelled on mbrowser's server) |

## 1. Install the host agent (Debian server)

```sh
git clone https://github.com/flesheatingbug/mcd.git
cd mcd/host
sudo ./install.sh            # asks which user it runs as, and whether it may manage services/packages
sudo mcd-host pair           # prints a one-time code and the certificate fingerprint
```

The agent runs as the user you choose (files and the terminal are that user's), joins the `docker` and
`systemd-journal` groups, and, if you allow it, gets a sudo rule for `systemctl` and `apt-get` only.
Other commands: `sudo mcd-host clients`, `sudo mcd-host revoke <id>`, `sudo mcd-host fingerprint`.
Logs: `journalctl -u mcd-host -f`. Remove: `sudo ./uninstall.sh` (`--purge` also deletes keys and pairings).

## 2. Install the client (CachyOS)

```sh
git clone https://github.com/flesheatingbug/mcd.git
cd mcd/client
./install.sh                 # pacman installs pyside6; the app goes to ~/.local/share/mcd-client
mcd-client                   # or "Mirror Clone Desktop" in the app menu
```

**Add Host…** → type the server's address (e.g. `192.168.1.20`) → **Connect** → check that the fingerprint matches
what `mcd-host pair` printed → type the code → **Fingerprint matches, pair**. The host's desktop opens.

* **Background / tray:** closing windows keeps it in the system tray (Plasma's tray). Settings has
  *Start in the tray when I log in* (writes `~/.config/autostart/mcd-client.desktop`).
* **Resolution:** the desktop size is the client's choice: *Follow window*, *Full screen* or a fixed size like
  1920 × 1080, per host from the menu at the top right, or as the default in Settings. Scale (100–200 %) applies at start.
* **Several hosts:** each saved host opens in its own desktop window; the tray menu lists them all.
* **Sync:** the host snapshot refreshes every 30 s (configurable); open apps refresh themselves. The last state is
  cached in `~/.cache/mcd`, so a desktop opens instantly and stays browsable while a host is offline.

## 3. The relay: reach hosts from anywhere, with users, passwords and two-factor

The relay is a Docker container on the same network as your hosts, with a web dashboard in the style of the
mbrowser server. It holds accounts, devices and hosts, and pipes connections from client apps to hosts.

```sh
cd mcd/relay
cp .env.example .env         # CONFIG_PATH, HTTP_PORT, PUID/PGID, TZ, optional TUNNEL_ALLOW=192.168.1.0/24
docker compose up -d --build
```

Open `http://<docker-host>:7421` and create the administrator. Put it behind Nginx Proxy Manager for https
(**Websockets support on**, no Access List), like the mbrowser server.

| Dashboard page | What you do there |
|---|---|
| Overview | hosts online, devices, users, open connections, recent activity |
| Hosts | **Add host**: its LAN address plus a code from `sudo mcd-host pair` (and the fingerprint, to be sure). The relay pairs with it once, checks it every minute, shows OS, memory, disks and uptime, **makes pairing codes on the host for you**, and lists and removes the devices paired with that host |
| Devices & codes | client apps signed in to the relay; remove one to cut it off. **New pairing code** lets a client join without typing a password |
| Users | add users, set or reset passwords, make admins, switch accounts off, reset someone's 2FA, and tick which hosts each user can open |
| Activity | sign-ins (and failed ones), devices added, codes made, changes |
| Account & security | change password, **two-factor (TOTP) with QR code and recovery codes**, web sessions, sign out everywhere |

**In the client:** *Add Host… → From a relay (sign in)*, type the relay address and sign in with your user name and
password (it asks for the authenticator code when 2FA is on), or use a pairing code from *Devices & codes*. Tick the
hosts you want and **Add selected**: the client gets a one-time code from the relay and pairs with each host
**end to end** through the tunnel, so the relay never holds the client's key for a host and cannot read the traffic.

Security notes: passwords are salted scrypt hashes; sessions are HttpOnly SameSite=Strict cookies with a CSRF token;
sign-ins are rate limited; a user only reaches the hosts ticked for them (admins reach all); the relay only connects to
private addresses (narrow it with `TUNNEL_ALLOW`). Locked out? `docker compose exec mcd-relay python -m app.cli
reset-password NAME` (also `disable-2fa NAME`, `make-admin NAME`, `list-users`).

Updating a host that was installed before the relay existed: `cd mcd && git pull && cd host && sudo ./install.sh`
(the relay needs mcd-host 0.2.0 to make pairing codes).

## 4. Client password

*Settings → This computer → Password* sets a password the client asks for when it starts, and optionally after
5–60 idle minutes (windows hide until you unlock from the tray). The tray menu has **Lock now**. Forgot it?
Delete `~/.config/mcd` and pair your hosts again.

## The drawn desktop

The host's `/etc/os-release` picks the look. A Debian server gets a GNOME-style desktop (Debian's default):
top bar with *Activities*, the host's clock and status, an Activities overview with search, app grid and dash,
and windows with header bars. Apps:

| App | Does |
|---|---|
| Files | browse, filter, hidden files, list/icon view, new folder, rename, copy/cut/paste, Trash (freedesktop), delete, properties, upload (button or drag and drop), download, *Open With Local App* (fetched, opened in a local app, saved back to the host automatically), *Open Terminal Here* |
| Terminal | the user's login shell on a PTY on the host; colours, scrollback (Shift+PgUp, wheel), Ctrl+Shift+C/V, middle-click paste |
| Containers | containers grouped by compose project, start/stop/restart/remove, logs, inspect, **Shell** (terminal inside a container); images |
| Services | systemd services, filter running/failed, start/stop/restart/enable/disable, status, journal |
| System Monitor | processes (sort, filter, end/kill/stop/continue), CPU and memory graphs, file systems |
| Software | installed packages, updates (check, update all), search and install, remove; output follows live |
| Text Editor | edit host files (Ctrl+S saves on the host) |
| Settings | about the host, paired devices (remove access), this computer's client settings |

Shortcuts: Ctrl+Alt+A overview, Ctrl+Alt+T terminal, Ctrl+Alt+E files.

## Security

* Pairing needs a one-time code made **on the host** (`mcd-host pair`, 10 minutes, one use, 5 wrong tries a minute).
* The host's self-signed certificate is pinned by its SHA-256 fingerprint at pairing; a changed certificate is refused.
* Each client gets its own token (stored hashed on the host); remove one with `mcd-host revoke` or Settings → Paired Devices.
* A paired client can do what the agent's user can do. Keep port 7420 on your LAN (or behind the relay), not open to the internet.

## Not done yet

KDE Plasma host look and a Plasma-style shell (next phase), Android and Windows
clients, folder uploads, pushed live events (apps poll for now), opening a host app's web UI through the relay.

## Protocol (v1)

HTTPS + JSON, `Authorization: Bearer <token>`. `GET /api/info`, `/api/fs/{places,list,stat,read}`, `PUT /api/fs/write`,
`POST /api/fs/{mkdir,rename,copy,trash,delete}`, `/api/docker/{containers,images,logs,inspect}` + `POST action`,
`/api/services{,/status,/journal}` + `POST action`, `/api/processes` + `POST signal`, `/api/packages/{installed,upgradable,search}`
+ `POST action` (returns a job; follow `GET /api/jobs/<id>?since=n`). Terminal: `GET /api/term?cols&rows&cwd` with
`Upgrade: mcd-term`, then frames of `type(1) len(4, big-endian) payload` both ways (`d` data, `r` resize "cols,rows", `x` exit).
