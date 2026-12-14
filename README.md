# Mirror Clone Desktop (mcd)

Open a computer from another computer and get **its desktop, drawn natively on yours**: its files, terminal, Docker
containers, services, processes and packages, as if you were sitting at it.

**There is no screen or window streaming of any kind.** The host agent describes the machine as data over an API
(a folder listing, a container's state, a log, terminal text), and the client draws its own desktop in the style of
the host's OS from that data and acts on the host directly.

```
 CachyOS laptop                                          headless Debian server
 ┌────────────────────────┐   TLS (pinned cert)         ┌───────────────────────────┐
 │ mcd  (the app)         │ ──────────────────────────▶ │ mcd host serve  (systemd) │
 │  tray icon, host list  │   JSON API + terminal text  │  files · docker · systemd │
 │  drawn Debian desktop  │                             │  processes · apt · PTY    │
 │  + hosting, can be off │                             │  users & groups           │
 └───────────┬────────────┘                             └─────────────▲─────────────┘
             │  from outside your network (optional)                  │
             └──────▶  mcd-relay (Docker)  ── raw pipe, cannot read ──┘
```

**One program, `mcd`.** Every computer gets the same program. On a desktop it is the app *and* it hosts that
computer (you can turn hosting off in the app). On a server without a screen it only hosts, and needs no Qt.

| Part | What |
|---|---|
| [`src/mcd_host`](src/mcd_host) | the host side: Python 3 standard library only, HTTPS on port 7420, the `mcd-host` systemd service |
| [`src/mcd_client`](src/mcd_client) | the app: PySide6 (Qt 6) with a tray icon; draws the host's desktop |
| [`src/mcd`](src/mcd) | the `mcd` command: `mcd` opens the app, `mcd host …` runs and manages hosting |
| [`relay/`](relay) | optional Docker relay: users, passwords, 2FA, devices and hosts in a web dashboard, plus the tunnel for reaching hosts from anywhere |

## 1. Install

The same installer on every Linux computer. Re-run it to update (pairings and settings are kept).

```sh
git clone https://github.com/flesheatingbug/mcd.git
cd mcd
sudo ./install.sh --headless     # a server with no screen (your Debian server): hosting only
sudo ./install.sh                # a desktop (CachyOS): the app + hosting
```

Without `--headless`/`--desktop` it picks desktop when the computer boots to a graphical login. Other options:
`--user NAME` (the account devices act as by default, normally you), `--port 7420`, `--no-hosting`
(install with hosting off). Everything goes to `/opt/mcd`, the command is `/usr/local/bin/mcd`.

**Updating from the old separate host/client:** `git pull`, then `sudo ./install.sh --headless` on the server
(`host/install.sh` still works and does the same) and `sudo ./install.sh` on the laptop. It moves the old
`/opt/mcd-host` and `~/.local/share/mcd-client` installs over, keeps pairings and your saved hosts, and removes the
old sudo rule (hosting now runs as root, see *Accounts* below).

### Windows 10 / 11

Download `MirrorCloneDesktop-<version>-Setup.exe` from the [latest release](https://github.com/flesheatingbug/mcd/releases/latest)
and run it. It installs for your account only (no admin needed; you can pick *all users*), with a Start menu entry,
an optional desktop icon and an optional *Start in the tray when I sign in*. A portable zip is there too.

* It is the same app as on Linux and draws the host's desktop the same way. Closing windows keeps it in the
  **system tray** (Windows 11 has no Quick Settings tiles for other apps; click the up arrow by the clock and drag the
  icon onto the taskbar to keep it visible).
* Settings, saved hosts and pairings live in `%APPDATA%\Mirror Clone Desktop`, the offline cache in `%LOCALAPPDATA%`.
  *Settings → This app → Autostart* uses the usual *Run at sign-in* entry (Task Manager → Startup apps shows it).
* **Updates** install themselves from GitHub releases; the app asks before restarting (see [docs/UPDATES.md](docs/UPDATES.md)).
* Hosting a Windows computer is not there yet, so the *Hosting* tab and tray item are hidden on Windows.
* Build it yourself: `powershell -ExecutionPolicy Bypass -File windows\build.ps1` (Python 3.11+, and Inno Setup 6
  for the installer). CI builds and tests it on every change (`.github/workflows/windows.yml`).

### Pair a device

On the computer you want to open:

```sh
mcd host pair                    # one-time code + certificate fingerprint (admins don't need sudo)
mcd host pair --as tomas         # this device may only act as tomas (not root)
```

On the other computer, in the app: **Add Host… → Directly with a pairing code** → address (e.g. `192.168.1.20`) →
**Connect** → check the fingerprint matches → type the code. The host's desktop opens. On a desktop you can also
make codes in **Settings → Hosting → Make a pairing code**.

Other commands: `mcd host clients`, `mcd host allow <id> tomas,root`, `mcd host revoke <id>`,
`mcd host fingerprint`, `mcd hosting on|off|status`. Logs: `journalctl -u mcd-host -f`.
Remove everything: `sudo ./uninstall.sh` (`--purge` also deletes keys and pairings).

### Hosting on or off

On a desktop, **Settings → Hosting** (or *Host this computer* in the tray menu) turns hosting on and off, shows the
address and fingerprint, makes pairing codes and lists the devices that can open this computer. Off means the
`mcd-host` service is stopped and won't start at boot; paired devices are kept. From a terminal: `mcd hosting off`.
The installer adds a polkit rule so administrators (sudo/wheel) can do this without typing a password.

### Accounts: who you are on the host

Hosting runs as root, and each device **acts as an account** on the host, like logging in as that user: files,
the terminal, trash, processes and permissions are that account's.

* The account chip at the top right of a drawn desktop shows who you are (red for root). Click it to switch:
  windows close and reopen as the new account.
* Each device has a list of accounts it may act as. By default `mcd host pair` allows your user and root;
  `--as tomas` or `--no-root` limits it, and `mcd host allow <id> …` changes it later.
* A device allowed root is a *manager*: in **Settings → Paired Devices** it sees every device, changes which
  accounts they may use (**Accounts…**) and makes pairing codes for chosen accounts. Other devices only see themselves.
* **Users & Groups** (an app on the drawn desktop) lists the host's login accounts. Administrators can add accounts,
  set passwords, make administrators (sudo/wheel), allow Docker, lock and delete. Anyone can change their own password.
* Docker needs root, sudo or the docker group; installing software, starting services and the full journal need an
  administrator. Other accounts only see and end their own processes.

### Updates

Desktops install new releases by themselves (servers only when you turn it on): `mcd update` checks and installs,
`mcd update --auto on|off` switches automatic installs, and *Settings → This app → Updates* does the same in the app.
Releases come from GitHub (`latest.json` on the newest release); how it works and how other platforms plug in is in
[docs/UPDATES.md](docs/UPDATES.md).

### Using the app

* **Background / tray:** closing windows keeps it in the system tray (Plasma's tray). Settings has
  *Start in the tray when I log in*.
* **Resolution:** the desktop size is the app's choice: *Follow window*, *Full screen* or a fixed size like
  1920 × 1080, per host from the menu at the top right, or as the default in Settings. Scale (100–200 %) applies at start.
* **Several hosts:** each saved host opens in its own desktop window; the tray menu lists them all.
* **Sync:** the host snapshot refreshes every 30 s (configurable); open apps refresh themselves. The last state is
  cached in `~/.cache/mcd`, so a desktop opens instantly and stays browsable while a host is offline.

## 3. The relay: reach hosts from anywhere, with users, passwords and two-factor

The relay is a Docker container on the same network as your hosts, with a web dashboard in the style of the
mbrowser server. It holds accounts, devices and hosts, and pipes connections from client apps to hosts.

**As a stack (Dockhand, Dockge, Portainer, or plain Compose):** paste [`relay/stack.yaml`](relay/stack.yaml) into a new
stack and deploy it. It uses the image `ghcr.io/flesheatingbug/mcd-relay:latest`. A GitHub Actions workflow builds
that image for amd64 and arm64 on every push that changes `relay/`. Before deploying, set PUID/PGID, TZ, the data
folder and, ideally, `TUNNEL_ALLOW` (your LAN, e.g. `192.168.1.0/24`). For Nginx Proxy Manager on a shared network,
the comments in the file say what to change. If the pull is refused after the first build, make the `mcd-relay`
package public on GitHub (Packages → mcd-relay → Package settings → Change visibility), or `docker login ghcr.io` first.

**Or build it from the repo:**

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
| Hosts | **Add host**: its LAN address plus a code from `mcd host pair` (and the fingerprint, to be sure). The relay pairs with it once, checks it every minute, shows OS, memory, disks and uptime, **makes pairing codes on the host for you**, and lists and removes the devices paired with that host |
| Devices & codes | client apps signed in to the relay; remove one to cut it off. **New pairing code** lets a client join without typing a password |
| Users | add users, set or reset passwords, make admins, switch accounts off, reset someone's 2FA, tick which hosts each user can open and **which host accounts** their devices may act as there (e.g. `tomas`, or `tomas,root`; empty = the host's default account, admins = any) |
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
| Files | browse, filter, hidden files, list/icon view, new folder, rename, copy/cut/paste (see below), Trash (freedesktop), delete, properties, upload (button or drag and drop, folders too), download, *Open With Local App* (fetched, opened in a local app, saved back to the host automatically), *Open Terminal Here* |
| Terminal | the account's login shell on a PTY on the host; colours, scrollback (Shift+PgUp, wheel), right-click Copy/Paste/Select All, Ctrl+Shift+C/V, middle-click paste |
| Users & Groups | the host's accounts: add, password, administrator, Docker access, lock, delete, *Act as this account* |
| Containers | containers grouped by compose project, start/stop/restart/remove, logs, inspect, **Shell** (terminal inside a container); images |
| Services | systemd services, filter running/failed, start/stop/restart/enable/disable, status, journal |
| System Monitor | processes (sort, filter, end/kill/stop/continue), CPU and memory graphs, file systems |
| Software | installed packages, updates (check, update all), search and install, remove; output follows live |
| Text Editor | edit host files (Ctrl+S saves on the host) |
| Settings | about the host, paired devices (which accounts each may use, pairing codes, remove access), this computer's app settings |

Shortcuts: Ctrl+Alt+A overview, Ctrl+Alt+T terminal, Ctrl+Alt+E files.

### Copy and paste

Copy and paste uses your computer's normal clipboard, so it works between hosts, your own apps and the drawn desktops:

* **Files on a host → the same host:** Ctrl+C / Ctrl+X, then Ctrl+V in another folder. The copy or move happens
  on the host.
* **Files on a host → your computer or another host:** after Ctrl+C the files are fetched into
  `~/.cache/mcd/clipboard` (up to 2 GB; the last three copies are kept). Then paste in Dolphin or Nautilus, or in
  another host's Files, which uploads them.
* **Your computer → a host:** copy files or folders in Dolphin, then Ctrl+V in a host's Files to upload them.
* **Text:** Ctrl+V in Files with text on the clipboard makes *Pasted text.txt*. In the terminal, pasting copied
  files types their paths. *Copy Path* in Files' right-click menu copies the paths as text. The Text Editor
  uses the normal clipboard.

## Security

* Pairing needs a one-time code made **on the host** (`mcd host pair`, 10 minutes, one use, 5 wrong tries a minute).
* The host's self-signed certificate is pinned by its SHA-256 fingerprint at pairing; a changed certificate is refused.
* Each client gets its own token (stored hashed on the host); remove one with `mcd-host revoke` or Settings → Paired Devices.
* A paired client can do what the agent's user can do. Keep port 7420 on your LAN (or behind the relay), not open to the internet.

## Android

[`android/`](android): a Kotlin app that draws the same desktops on a phone. Scan a QR code from the relay to sign the
phone in or pair a host, or scan the QR code another app shows (*Add Host → From a relay → Show a QR code*) to let
that device into the relay. It has a Quick Settings tile for background sync. See [android/README.md](android/README.md).

## Not done yet

KDE Plasma host look and a Plasma-style shell (next phase), hosting a Windows computer, folder uploads, pushed live events (apps poll for now), opening a host app's web UI through the relay.

## Protocol (v1)

HTTPS + JSON, `Authorization: Bearer <token>`. `GET /api/info`, `/api/fs/{places,list,stat,read}`, `PUT /api/fs/write`,
`POST /api/fs/{mkdir,rename,copy,trash,delete}`, `/api/docker/{containers,images,logs,inspect}` + `POST action`,
`/api/services{,/status,/journal}` + `POST action`, `/api/processes` + `POST signal`, `/api/packages/{installed,upgradable,search}`
+ `POST action` (returns a job; follow `GET /api/jobs/<id>?since=n`). Terminal: `GET /api/term?cols&rows&cwd` with
`Upgrade: mcd-term`, then frames of `type(1) len(4, big-endian) payload` both ways (`d` data, `r` resize "cols,rows", `x` exit).
