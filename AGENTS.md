# Ubermoc Speech Desktop work process

Linux desktop edition of Ubermoc Speech. `main.py` + `py_modules/` are the backend shared with the Decky plugin (github.com/ubermoc/Ubermoc-Speech); `desktop/` is the service, the `decky` stand-in (`desktop/shim/decky.py`) and the settings page. Version lives in `VERSION`.

## Every change
1. Make the change.
2. Run the tests: `python3 -m unittest discover -s tests -v` (`test_voicetest ... free_mb` fails in sandboxes with no free disk allowance; that is not a code bug).
3. Reinstall to try it: `./scripts/install-desktop.sh`.

Keep `main.py` and `py_modules/` in step with the Decky repo; do not make the backend depend on anything desktop-only.
