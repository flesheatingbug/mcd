# Updates

All Mirror Clone Desktop apps (Linux, Windows, Android) update from **GitHub releases** of
`flesheatingbug/mcd`. One version number covers every platform, and one manifest says what the newest release is.

## The manifest

Every release has an asset called `latest.json`. Its URL never changes:

```
https://github.com/flesheatingbug/mcd/releases/latest/download/latest.json
```

```json
{
  "version": "0.3.1",
  "tag": "v0.3.1",
  "date": "2026-12-14T10:00:00Z",
  "notes": "https://github.com/flesheatingbug/mcd/releases/tag/v0.3.1",
  "platforms": {
    "linux":   {"file": "mcd-linux-0.3.1.tar.gz", "url": "https://github.com/.../mcd-linux-0.3.1.tar.gz",
                "sha256": "…", "size": 86355, "install": "sudo ./install.sh"},
    "windows": {"file": "…", "url": "…", "sha256": "…", "size": 0},
    "android": {"file": "…", "url": "…", "sha256": "…", "size": 0, "version_code": 301}
  }
}
```

The publish job adds `url`, `sha256` and `size`. Any other keys a platform puts in its `platform.json` are copied
as they are, like `version_code` or `install` above.

## Rules for every app

1. **When to check.** Check at start, then every 6 hours. Use a plain HTTPS GET that follows redirects. Send
   `User-Agent: mcd-updater/<version>`. If the check fails, stay quiet and try again later.
2. **Comparing versions.** Read `MAJOR.MINOR.PATCH`, ignore a leading `v`, and compare the three numbers in order.
   Only update when the manifest's version is higher than the running one.
3. **Before installing.** Download `platforms.<yours>.url` and check the file's SHA-256 against `sha256`. If they
   differ, throw the file away and do not install it.
4. **Automatic installs.** The person controls this with an on/off setting.
   * Linux: on by default for desktop installs, off for headless servers.
   * Windows and Android: on by default, but the app asks before restarting.
5. **Without automatic installs.** The app shows "Version X is available" with an **Install** button.
6. **A platform missing from the manifest.** That release has no build for that platform yet, so it isn't an update
   there.
7. **The host doesn't have to match the client.** Clients and hosts can run different versions. The host API is
   versioned by `PROTOCOL` (now 1) and only gains backward-compatible additions within a protocol version.
   `/api/info` reports `agent.version` and `agent.update {latest, available, auto}`, so a client can show
   "this host has an update".

## Linux (done)

Linux updates are installed by root:

* **Automatic installs.** `mcd-update.timer` runs `mcd update --if-auto` every 6 hours. It runs even when hosting
  is off. The setting is `MCD_AUTO_UPDATE` in `/etc/default/mcd-host`; change it with `mcd update --auto on|off`
  or the checkbox in the app.
* **What `mcd update` does.** It downloads the tarball, checks its SHA-256 and unpacks it. It refuses odd paths in
  the archive. Then it runs the bundled `install.sh --update` in its own systemd unit, because the installer
  restarts `mcd-host`. The log is `/var/log/mcd-update.log`.
* **In the app.** *Settings → This app → Updates* shows the version and has **Check now**, **Install** and
  *Install updates automatically*. It asks the hosting agent over the local socket, or uses `pkexec mcd update`
  when hosting is off. Once a newer version is on disk, the tray offers *Restart to finish updating*.
* **Testing.** `MCD_UPDATE_URL=http://…/latest.json` points the updater at a test manifest.

## Windows (done)

* **Where.** `src/mcd_client/winupdate.py`, only in the installed app (the packaged exe). Set `MCD_UPDATE_URL` to
  try it from a source checkout on Windows.
* **Automatic installs** (on by default, *Settings → This app → Updates*, stored as `auto_update` in the app's
  config): the newer installer is downloaded to `%TEMP%\MirrorCloneDesktop-update` and its SHA-256 checked in the
  background, then a tray notification and the tray item *Update to X…* ask before restarting. With it off, the
  same row and tray item offer **Install X**.
* **Installing.** The app starts the installer with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` and quits. The
  installer upgrades in place (same install mode as before) and starts the app again with `--background`.
  A silent install given `/nolaunch=1` does not start the app (CI uses this).
* **Hosting.** The hosting task runs the same exe, so the installer first runs `hosting pause` (the host stops and
  frees its files) and at the end `hosting resume`. The uninstaller runs `hosting remove`.
* **Release files.** The `windows` job in `release.yml` uploads `MirrorCloneDesktop-<version>-Setup.exe` (the
  manifest's `file`) and a portable zip (`portable` in the manifest).

## Linux AppImage (done)

* **What.** `MirrorCloneDesktop-<version>-x86_64.AppImage`: the desktop app with its own Python 3.12, PySide6 and
  pyte, built by `appimage/build.sh` (CI: `.github/workflows/appimage.yml`; release: the `appimage` job). Every
  release also has `MirrorCloneDesktop-x86_64.AppImage`, so
  `https://github.com/flesheatingbug/mcd/releases/latest/download/MirrorCloneDesktop-x86_64.AppImage` is always the
  newest. The manifest key is `appimage`.
* **Installing.** On first start the app offers *Add to app menu*: it copies itself to
  `~/Applications/MirrorCloneDesktop.AppImage` and writes `~/.local/share/applications/mcd-client.desktop` and the
  icon (also in *Settings → This app → App menu*). Hosting is a system service, so the Hosting panel has
  **Install hosting…**: it copies the installer out of the AppImage and runs `pkexec sh install.sh --headless
  --auto-update yes --user <you>`. That part then updates itself as root like any Linux install.
* **Updating** (same code and settings as Windows, `src/mcd_client/winupdate.py`): the new AppImage is downloaded
  next to the running one as `.<name>.new`, its SHA-256 checked, then on *Restart and update* it replaces the old
  file and the app starts again in the tray. The folder must be writable (it is in `~/Applications`).

## Making a release

1. Raise `__version__` in `src/mcd_host/__init__.py`. The client and the launcher use the same version.
2. Merge it to main. `.github/workflows/release.yml` sees a version with no tag yet, builds each platform, writes
   `latest.json` with `.github/scripts/manifest.py`, and publishes the GitHub release `v<version>`, marked as latest.
   (Pushing a tag `v0.4.1` by hand, or running the workflow with a tag, still works.)
3. The relay image is separate: `.github/workflows/relay-docker.yml` publishes `ghcr.io/flesheatingbug/mcd-relay`
   as `latest` and as its own version (`relay/app/__init__.py`) whenever `relay/` changes on main.

## Adding a platform to the release (Windows, Android)

In `.github/workflows/release.yml`:

1. **Add a build job.** Add a job (for example `windows`, `runs-on: windows-latest`) with `needs: version`. Use
   `${{ needs.version.outputs.version }}` as the version, and check out `${{ needs.version.outputs.tag }}`.
2. **Upload an artifact.** Upload one named **`release-<platform>`**. It holds the file to download plus a
   `platform.json`:

   ```json
   {"platform": "windows", "file": "mcd-setup-0.3.1.exe"}
   ```

   Android adds `"version_code": 301` (MAJOR\*10000 + MINOR\*100 + PATCH).
3. **Hook it into publish.** Add the job to `publish.needs`.

How each app installs its update:

* **Windows.** Download the installer to `%TEMP%`, check the SHA-256, then run it silently (Inno Setup
  `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`) after the app quits. The installer restarts the app in the tray.
* **Android.** Download the APK and check the SHA-256. Install it with `PackageInstaller`, which needs the
  `REQUEST_INSTALL_PACKAGES` permission. Android asks the person to confirm. Releases must be signed with the same
  key every time, or Android refuses the update. A Play Store build would skip all of this and update through Play.
