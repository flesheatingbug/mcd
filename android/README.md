# Mirror Clone Desktop for Android

Open your hosts from a phone. Like the desktop app, it **draws** each host's desktop from data the host sends
(files, terminal text, containers, services, processes, packages). Nothing is streamed.

* **QR pairing.** Scan a code from the relay to sign this phone in (*Devices & codes → New pairing code*) or to pair
  one host (*Hosts → Make pairing code*). Scan a code shown by another app (desktop: *Add Host → From a relay →
  Show a QR code*) to let that device into the relay: the phone shows the device's name, address and a 6-digit
  code to compare, then you approve or deny it.
* **Hosts.** Through a relay (from anywhere) or directly on the same network (`sudo mcd host pair` on the host).
  TLS runs end to end with each host and its certificate is pinned, so a relay only passes encrypted bytes.
* **The desktop.** GNOME look for Debian, Ubuntu, Fedora and most hosts; Plasma look when the host runs KDE
  (or pick one in Settings). Apps: Files, Terminal, Containers, Services, System Monitor, Software, Text Editor,
  Users & Groups, Settings. The top bar's menu switches the account you act as on the host.
* **Desktop size.** *Settings → Desktop size* (50–150 %) is this phone's "resolution" for drawn desktops.
* **Background and Quick Settings.** *Run in the background* keeps hosts checked and their desktops synced (a quiet
  notification shows how many are online). Add the **MCD** tile to Quick Settings: tap turns background sync on or
  off, the subtitle shows hosts online, long press opens the app.
* **Offline.** The last answers from each host are kept, so a desktop opens instantly and can be browsed while the
  host is offline.
* **Updates.** Release builds update themselves from GitHub releases (docs/UPDATES.md); Android asks you to confirm.

## Install

Debug builds come from GitHub Actions on every push: open the **Android** workflow run, download the
`mcd-android-debug` artifact and install the APK (allow installing from your browser or file manager). They are
signed with the public key in `app/debug.keystore`, so each one installs over the last, but they do not update
themselves. Release builds are attached to GitHub releases as `mcd-android-<version>.apk`.

## Build

```sh
cd android
./gradlew :app:assembleDebug          # needs the Android SDK (ANDROID_HOME) and JDK 17+
```

`core/` is plain Kotlin (the host protocol, pinned TLS, relay tunnel, mcd:// links and the terminal emulator) and
builds and tests without the SDK:

```sh
MCD_CORE_ONLY=1 ./gradlew :core:test
# against a live relay with at least one host:
MCD_CORE_ONLY=1 MCD_TEST_RELAY=http://192.168.1.10:7421 MCD_TEST_USER=admin MCD_TEST_PASS=... ./gradlew :core:test
```

## Release signing

Android only installs an update signed with the same key as the installed app, so make the key once and keep it:

```sh
keytool -genkeypair -keystore mcd-release.jks -alias mcd -keyalg RSA -keysize 4096 -validity 20000
base64 -w0 mcd-release.jks      # paste into the secret ANDROID_KEYSTORE_B64
```

Repository secrets used by `.github/workflows/release.yml`: `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`,
`ANDROID_KEY_ALIAS` (`mcd` above) and `ANDROID_KEY_PASSWORD`. Without them a release has no Android APK.
For local release builds put the same values in `android/keystore.properties` (`storeFile`, `storePassword`,
`keyAlias`, `keyPassword`); it is ignored by git.

## QR links

| Link | Shown by | Does |
|---|---|---|
| `mcd://pair?r=<relay>&c=<code>` | relay: Devices & codes → New pairing code | signs this phone in to the relay |
| `mcd://host?r=<relay>&a=<host:port>&f=<sha256>&c=<code>&n=<name>` | relay: Hosts → Make pairing code | pairs one host end to end |
| `mcd://link?r=<relay>&i=<id>&k=<check>` | another client that is not signed in yet | approve it from this phone |

The relay side is in `relay/app/qrlink.py`.
