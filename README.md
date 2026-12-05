# Ubermoc Speech Desktop

Hold-to-talk speech to text for the Linux desktop: hold an activator, speak, let go, and the transcribed text
is typed into whatever has focus. Transcription is local ([whisper.cpp](https://github.com/ggml-org/whisper.cpp)
and [parakeet.cpp](https://github.com/mudler/parakeet.cpp) models). This is the desktop edition of
[Ubermoc Speech](https://github.com/ubermoc/Ubermoc-Speech), the Decky Loader plugin for the Steam Deck; it runs
the same backend without Decky Loader or Steam.

The same backend also runs as a normal Linux desktop service, with no Decky Loader and no Steam: a systemd
**user** service starts it when you log in, and a small settings page opens at `http://127.0.0.1:8177`
(this computer only; also in your app menu as "Ubermoc Speech"). Hold the activator, speak, let go, and the
text is typed into whatever has focus, on X11 and Wayland.

```
./scripts/install-desktop.sh      # from a checkout or an unpacked release zip; no root needed
./scripts/uninstall-desktop.sh    # removes the service; models and settings are kept
```
- Installs to `~/.local/opt/ubermoc-speech`; settings go to `~/.config/ubermoc-speech` and
  `~/.local/share/ubermoc-speech` (models stay where they were, so Decky and desktop share them).
- Logs: `journalctl --user -u ubermoc-speech -f`; speech server logs in `~/.local/state/ubermoc-speech`.
- Needs `parecord` or `pw-record`, read access to `/dev/input` (activator) and write access to `/dev/uinput`
  (typing). On most desktops the logged-in user already has both; if not, the installer prints the fix.
- The settings page covers the activator, models (download, use, delete), voice detector, typing speed,
  spoken symbols, the before/after keys and a typing test. Rumble and the voice test are Decky-only for
  now. The page only answers requests from this computer.
- **Tray icon and start at login**: a microphone icon sits in the notification area (KDE Plasma, or any desktop
  with a StatusNotifier tray; needs `python3-gi`). Clicking it shows a menu with the everyday settings, so the page
  is not needed: main and secondary model, keep both loaded, voice detector per model, typing speed, spoken symbols,
  the settings of the application in front (model, speed, voice detector, or give it its own settings), *Start at
  login* and Quit. *More settings…* opens the full page. Start at login is on by default (the systemd user unit is
  enabled); an update keeps it off if you turned it off.
- **Per-application overrides**: the page has an *Applications overrides* section. Pick an application that
  had focus lately and give it its own activator, model, typing speed, spoken symbols, voice detector and
  before/after keys; anything left on Global follows the options above. The service learns which window
  has focus from KDE Plasma (a small KWin script, needs `python3-gi`; Wayland and X11) or from `xdotool`
  on X11. On other desktops (GNOME, sway, Hyprland) the focused application is unknown, so every
  dictation uses the Global options. Proton games share the Steam appid key with the Decky edition.
- The service starts at login, not before it, because the microphone belongs to your audio session.
- Update by running the install script again from a newer checkout or release zip.

## Tests
`python3 -m unittest discover -s tests -v`

## Licence
Copyright (c) 2026 ubermoc. All rights reserved. This is **not** open source; see `LICENSE`. Third-party
components (whisper.cpp and others) keep their own licences, see `THIRD_PARTY.md`.
