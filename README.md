# Streaming Remote

A network remote for streaming players: point it at the player's IP address and control it from Windows or Android, on the same network or over a VPN.

## Downloads

Get the latest files from **[Releases](https://github.com/wesleyg2005/streaming-remote/releases/latest)**:

| File | For | How to install |
|---|---|---|
| [`StreamingRemote.exe`](https://github.com/wesleyg2005/streaming-remote/releases/latest/download/StreamingRemote.exe) | Windows 10/11 | Just run it. If SmartScreen appears: **More info → Run anyway**. |
| [`StreamingRemote.apk`](https://github.com/wesleyg2005/streaming-remote/releases/latest/download/StreamingRemote.apk) | Android 7+ | Download on the phone, tap it, allow **Install unknown apps** once. |

## Features

- D-pad, OK, Back, Home, Power, Replay, Options, Search, play/pause, rewind/fast-forward, volume, mute
- Hold arrows / volume / rewind / fast-forward to repeat
- Type text into search boxes and logins
- Installed apps with icons; tap to launch
- TV inputs (HDMI 1–4, tuner, AV), channel up/down, power on/off (TV models)
- Remembers the last player and recent IPs
- Android: haptic feedback, screen stays awake
- Windows: keyboard shortcuts (arrows, Enter = OK, Esc = Back, H = Home, Space = play/pause, `,` `.` = rew/fwd, `-` `=` = volume, M = mute)

## Windows command line

```
StreamingRemote.exe 192.168.1.50 home         press Home
StreamingRemote.exe 192.168.1.50 up 3         press Up three times
StreamingRemote.exe 192.168.1.50 text "hello" type text
StreamingRemote.exe 192.168.1.50 apps         list apps and their ids
StreamingRemote.exe 192.168.1.50 launch 12    launch an app by id
StreamingRemote.exe 192.168.1.50 info         device details
StreamingRemote.exe --lan                     also serve the remote to phones at http://<pc-ip>:8070
```

Settings are stored in `%APPDATA%\StreamingRemote\config.json`.

## Requirements

- The player's mobile-app / network control setting must allow control from other devices.
- The phone or PC must reach the player's IP on **TCP 8060** (open that port in the firewall when controlling across subnets or a VPN).

## Project layout

```
web/index.html     the remote screen, shared by both apps
desktop/           Windows app (Python + pywebview, packaged with PyInstaller)
android/           Android app (Kotlin, WebView)
.github/workflows  builds both on every push; a v* tag publishes a release
```

To publish a release: **Actions → Build → Run workflow**, enter the version (e.g. `1.0.1`), click **Run workflow**. (Pushing a `v*` tag works too.)
