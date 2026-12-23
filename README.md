# Mirror Clone Desktop

Open your computers from anywhere and get **their desktop, drawn natively on yours**: files, terminal, Docker
containers, services, processes, packages and users, as if you were sitting at them.

**Nothing is streamed.** It is not a remote desktop. The computer you open (the *host*) describes itself as data
(a folder listing, a container's state, a log, terminal text), and your app draws its own desktop in the style of
the host's OS from that data and acts on the host directly. So it is fast, works on a weak connection, and the desktop
size is whatever suits *your* screen.

<p align="center"><img src="docs/screenshots/overview.png" width="720" alt="A Debian server's desktop drawn by the app"></p>

## Download

| You want to… | Get this | |
|---|---|---|
| Use it on a **Linux desktop** (CachyOS, Fedora, Ubuntu…) | [**MirrorCloneDesktop-x86_64.AppImage**](https://github.com/flesheatingbug/mcd/releases/latest/download/MirrorCloneDesktop-x86_64.AppImage) | updates itself |
| Use it on **Windows 10 / 11** | [**MirrorCloneDesktop-Setup.exe**](https://github.com/flesheatingbug/mcd/releases/latest/download/MirrorCloneDesktop-Setup.exe) · [portable zip](https://github.com/flesheatingbug/mcd/releases/latest/download/MirrorCloneDesktop-portable.zip) | updates itself |
| Use it on an **Android phone** | [**mcd-android.apk**](https://github.com/flesheatingbug/mcd/releases/latest/download/mcd-android.apk) | updates itself |
| Open a **Linux server** (no screen) | [**mcd-linux.tar.gz**](https://github.com/flesheatingbug/mcd/releases/latest/download/mcd-linux.tar.gz), see [step 2](#2-install-it-on-the-server-you-want-to-open) | updates itself if you turn it on |
| Reach your computers **from outside your home** | the relay, a Docker stack: [`relay/stack.yaml`](relay/stack.yaml), see [step 1](#1-optional-the-relay-reach-your-computers-from-anywhere) | image `ghcr.io/flesheatingbug/mcd-relay` |

All files: [latest release](https://github.com/flesheatingbug/mcd/releases/latest) ·
[all releases](https://github.com/flesheatingbug/mcd/releases).

```
 your laptop / phone                                       your server
 ┌────────────────────────┐   encrypted, pinned cert    ┌───────────────────────────┐
 │ Mirror Clone Desktop   │ ──────────────────────────▶ │ mcd hosting (a service)   │
 │  draws the server's    │   data, not pictures        │  files · docker · systemd │
 │  desktop natively      │                             │  processes · apt · shell  │
 └───────────┬────────────┘                             └─────────────▲─────────────┘
             │  from outside your network (optional)                  │
             └──────▶  relay (Docker)  ── passes it through, cannot read it ──┘
```

## Get started in three steps

### 1. (Optional) The relay: reach your computers from anywhere

Skip this if you only use it at home. The relay is a small Docker container on your home network with a web
dashboard for users, passwords, two-factor, devices and hosts. GitHub builds the image; nothing is built on your server.

**Portainer (updates itself from GitHub):** *Stacks → Add stack → Repository*

| Field | Value |
|---|---|
| Repository URL | `https://github.com/flesheatingbug/mcd` |
| Repository reference | `refs/heads/main` |
| Compose path | `relay/stack.yaml` |
| GitOps updates | on: *Polling* every hour, *Re-pull image* on, *Force redeployment* on |
| Environment variables | `PUID`, `PGID`, `TZ`, `CONFIG_PATH` (data folder), `TUNNEL_ALLOW` (your LAN, e.g. `192.168.1.0/24`) |

**Dockge, Dockhand or plain Docker Compose:** paste [`relay/stack.yaml`](relay/stack.yaml) into a new stack and
deploy. Update with *pull and redeploy*, or `docker compose pull && docker compose up -d`.

Then open `http://<your-server>:7421`, create the administrator account and turn on two-factor
(*Account & security*). For https from outside, put it behind Nginx Proxy Manager with **Websockets support** on.

### 2. Install it on the server you want to open

On the server (Debian, Ubuntu, Arch…), as a user with sudo:

```sh
curl -fLO https://github.com/flesheatingbug/mcd/releases/latest/download/mcd-linux.tar.gz
tar xzf mcd-linux.tar.gz && cd mcd-*/
sudo ./install.sh --headless
```

Then just type **`mcd`**. It opens a menu in the terminal:

```
Mirror Clone Desktop 0.5.0  ·  fileserver
  Hosting: on at 192.168.1.20:7420, 1 paired device(s)

  1  Pair a device (QR code)
  2  Paired devices
  3  Add this computer to a relay
  4  Turn hosting off
  5  Updates
  6  Certificate fingerprint
  q  Quit
```

* **1 Pair a device** shows a QR code in the terminal, waits, and tells you when the device has paired.
* **3 Add this computer to a relay** signs in to your relay and adds this server to it for you.
* **5 Updates** checks, installs, and turns automatic updates on or off.

On a Linux **desktop** you can install the same way with `sudo ./install.sh` (app + hosting), or use the AppImage
and press **Install hosting…** in *Settings → Hosting*.

### 3. Open it from your laptop or phone

Install the app ([downloads](#download)), then pair it with your server. Pairing works the same everywhere:
the host (or the relay) shows a **QR code**, and under it an `mcd://` link.

| On | How to pair |
|---|---|
| **Android** | tap **Scan QR code** and point it at the QR code |
| **Linux / Windows app** | **Add Host… → Paste an mcd:// link**, paste the link shown under the QR code |
| Through the **relay** | on the dashboard press **Connect a device** (scan or paste), then pick the hosts you may open |
| By hand | **Add Host… → Directly with a pairing code**: the server's address, check the fingerprint, type the code |

The host's desktop opens. Closing the window keeps the app in the system tray; double-click a host to open it again.

**AppImage tips:** `chmod +x MirrorCloneDesktop-x86_64.AppImage` (or *Properties → Allow executing*) and run it.
On first start it offers to **add itself to your app menu** (it moves to `~/Applications`). It checks GitHub for
updates every few hours and asks before restarting into the new version.

## Using the app

* **Several hosts:** each host opens in its own desktop window; the tray menu lists them all.
* **Desktop size:** *Follow the window*, *Full screen* or a fixed size like 1920 × 1080, per host from the menu at the
  top right, or as the default in *Settings*. Scale (100–200 %) applies at the next start.
* **Works offline:** the last state of each host is cached, so a desktop opens instantly and stays browsable while
  the host is offline. It syncs every 30 seconds (you can change this).
* **Host this computer:** *Settings → Hosting* (or *Host this computer* in the tray menu) turns hosting on and off,
  shows a **QR code** to pair a device, and lists and removes the devices that can open this computer.
* **App password:** *Settings → This app → Password* locks the app at start and, if you like, after 5–60 idle
  minutes. The tray menu has **Lock now**. Forgot it? Delete `~/.config/mcd` and pair your hosts again.
* **Updates:** *Settings → This app → Updates* shows the version, **Check now**, **Install** and
  *Install updates automatically*.

### Windows

The installer needs no admin rights (you can pick *all users*) and offers a desktop icon and *Start in the tray when
I sign in*. Windows 11 hides tray icons under the up arrow by the clock; drag the icon onto the taskbar to keep it
visible.

**Open a Windows PC from your other devices.** On the PC:

1. Open *Settings → Hosting* in the app (or *Host this computer* in the tray menu) and tick **Host this computer**.
2. Windows asks for administrator approval once. It is for a background task that starts with the PC, also before
   you sign in, and a firewall rule for port 7420 that only lets private networks in. If your account is not an
   administrator, it also gets the Windows right to run tasks while signed out. Uninstalling the app undoes all of it.
3. Press **Pair a device (QR code)…** and scan it with the phone, or paste the link in another computer's app. For
   the relay, use the PC's address and a pairing code under *Hosts → Add host*.

<p align="center"><img src="docs/screenshots/windows-host.png" width="720" alt="A Windows PC drawn by the app"></p>

Your other devices then draw a Windows 11 style desktop with File Explorer, PowerShell, Task Manager, Services, Apps
(winget), Notepad and, with Docker Desktop, Containers. A few things work differently from a Linux host:

* Devices use the PC **as you**, the account that turned hosting on. There is no switching between accounts.
* Services, other accounts' processes and programs installed for everyone need **Allow administrator tasks from paired
  devices** (off by default). With it on, paired devices, and programs running as you on the PC, can change
  anything without Windows asking.
* The PC has to be on and awake. Set *Settings → System → Power* to never sleep if you want to reach it any time.
* Hosting is updated together with the app on the PC, so when the app updates itself there.

### Android

Scan QR codes to sign the phone in to the relay or pair a host, and scan the QR code another app shows to let that
device into the relay. A Quick Settings tile keeps hosts synced in the background. See
[android/README.md](android/README.md).

## The relay dashboard

<p align="center"><img src="docs/screenshots/relay-connect-device.png" width="640" alt="Connect a device on the relay dashboard"></p>

| Dashboard page | What you do there |
|---|---|
| Overview | hosts online, devices, users, open connections, recent activity, **Connect a device** (also in the sidebar on every page): a QR code that signs a phone (scan) or computer (paste the link) in to the relay |
| Hosts | **QR code** on each host: pairs a device with that one host. **Add host**: its LAN address plus a code from `mcd host pair` (and the fingerprint, to be sure), or run `mcd` on the host and choose *Add this computer to a relay*. The relay pairs with it once, checks it every minute, shows OS, memory, disks and uptime, **makes pairing codes on the host for you**, and lists and removes the devices paired with that host |
| Devices & codes | client apps signed in to the relay; remove one to cut it off. **New pairing code** lets a client join without typing a password |
| Users | add users, set or reset passwords, make admins, switch accounts off, reset someone's 2FA, tick which hosts each user can open and **which host accounts** their devices may act as there (e.g. `tomas`, or `tomas,root`; empty = the host's default account, admins = any) |
| Activity | sign-ins (and failed ones), devices added, codes made, changes |
| Account & security | change password, **two-factor (TOTP) with QR code and recovery codes**, web sessions, sign out everywhere |


Users signed in from the app see only the hosts ticked for them. Each host is paired **end to end** through the
relay, so the relay never holds a client's key for a host and cannot read the traffic.

Locked out? `docker exec -it mcd-relay python -m app.cli reset-password NAME` (also `disable-2fa NAME`,
`make-admin NAME`, `list-users`).

## Accounts: who you are on the host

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


## Server commands

| Command | Does |
|---|---|
| `mcd` / `mcd menu` | the terminal menu |
| `mcd host pair` | a QR code, one-time code and fingerprint (`--as tomas` or `--no-root` limits what the device may act as) |
| `mcd host clients` / `allow <id> tomas,root` / `revoke <id>` | list paired devices, change their accounts, remove one |
| `mcd hosting on\|off\|status` | turn hosting on or off |
| `mcd update` / `mcd update --auto on\|off` | install the newest release now / automatically |
| `journalctl -u mcd-host -f` | the log |
| `sudo /opt/mcd/uninstall.sh` | remove it (`--purge` also deletes keys and pairings) |

Installer options: `--user NAME` (the account devices act as by default), `--port 7420`, `--no-hosting`,
`--auto-update yes|no`. Re-run it to update; pairings and settings are kept. Installing from a git clone
(`git clone https://github.com/flesheatingbug/mcd && cd mcd && sudo ./install.sh`) works too.

## The drawn desktop

A Windows PC gets a Windows 11 style desktop: a taskbar, a Start menu and title bars. On Linux the host's
`/etc/os-release` picks the look. A Debian server gets a GNOME-style desktop (Debian's default):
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

## For developers

| Folder | What |
|---|---|
| [`src/mcd_host`](src/mcd_host) | the host side: HTTPS on port 7420, the `mcd-host` systemd service, the terminal menu; Python 3 standard library only on Linux. `win/` is the Windows version (psutil, cryptography), picked in `osapi.py` |
| [`src/mcd_client`](src/mcd_client) | the app: PySide6 (Qt 6) with a tray icon; draws the host's desktop |
| [`src/mcd`](src/mcd) | the `mcd` command |
| [`relay/`](relay) | the Docker relay: dashboard and tunnel |
| [`appimage/`](appimage), [`windows/`](windows), [`android/`](android) | packaging for each platform |

Releases: raise `__version__` in `src/mcd_host/__init__.py` and merge to main; GitHub Actions builds every platform
and publishes the release. How updates work: [docs/UPDATES.md](docs/UPDATES.md).

Not done yet: a KDE Plasma host look, managing Windows accounts from another device, pushed live events (apps poll for now), opening a
host app's web UI through the relay.

### Protocol (v1)

Paths always use `/`. A Windows host shows `C:\Users\Tomas` as `/C:/Users/Tomas`, a network share as `//server/share`,
and its drives as the folder `/`.

HTTPS + JSON, `Authorization: Bearer <token>`. `GET /api/info`, `/api/fs/{places,list,stat,read}`, `PUT /api/fs/write`,
`POST /api/fs/{mkdir,rename,copy,trash,delete}`, `/api/docker/{containers,images,logs,inspect}` + `POST action`,
`/api/services{,/status,/journal}` + `POST action`, `/api/processes` + `POST signal`, `/api/packages/{installed,upgradable,search}`
+ `POST action` (returns a job; follow `GET /api/jobs/<id>?since=n`). Terminal: `GET /api/term?cols&rows&cwd` with
`Upgrade: mcd-term`, then frames of `type(1) len(4, big-endian) payload` both ways (`d` data, `r` resize "cols,rows", `x` exit).
