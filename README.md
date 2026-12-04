# Samwise Companion by Kayock 0.2.0

A loopback-only browser dashboard and persistent SQLite job queue. Version 0.2.0 adds Kayock Voice discovery, durable WAV synthesis jobs, browser audio retrieval, and opt-in native Windows speaker playback. The actual Samwise Dot independently discovered and submitted an attended speech job, completed native playback, and safely retried it without duplicate playback. This does not qualify unattended speech, microphone input, or continuous conversation. Windows is the primary target; Ubuntu is secondary. No WSL, Docker, paid API, model download or cloud account is required. The optional local Ollama adapter and automatic speaker playback are disabled by default.

## Before running

Extract the ZIP into a **new directory**. Compare its external SHA-256 first; then `cd samwise-companion-0.2.0` and run `python -I tools/verify_release.py` **before** creating a virtual environment there. The manifest checks for missing, modified **and extra** files. A checksum detects differences; it is not a publisher signature. `0.2.0` is the canonical PEP 440 runtime/package version and `v0.2.0` is the Git tag and release label.

Use a private per-user directory on a local filesystem, not a network share, shared machine account or cloud-synced folder. Start in the foreground as an ordinary user. Do not run elevated. No service is needed. Stop the foreground server with Ctrl+C and wait for shutdown before moving data or changing releases.

## Windows (PowerShell)

From the extracted root, run `.\install.ps1`, then `.\run.ps1`. Open <http://127.0.0.1:8787/> in a local browser. Use `.\uninstall.ps1` for removal; data should be retained on a normal uninstall. See `UPGRADING.md` for the supported ownership, backup, rollback and removal procedure before using an existing data directory. Do not change machine-wide PowerShell execution policy for this application.

The measured configuration is 64-bit CPython **3.14.6** on Windows 11. Use CPython 3.13 or later for native private directory creation; other interpreter/Windows combinations were not qualified here. The default data location is `%LOCALAPPDATA%\samwise-companion`. Leave the final directory absent for a fresh install; the installer deliberately refuses even an empty directory it did not create.

## Ubuntu

From the extracted release root, run `bash install.sh`, then `bash run.sh`. Use `bash uninstall.sh` for normal removal. The optional systemd user unit is not required for foreground operation. `python3 -m venv` requires the distribution's venv support. An Ubuntu systemd boot, stop and upgrade must be verified on Ubuntu, not inferred from running source tests on Windows.

## Operation

- `SAMWISE_DATA_DIR` selects the private application directory; `SAMWISE_PORT` selects the loopback port. Use the same values for installation, launch and removal.
- Kayock Voice defaults to `http://10.0.0.45:8768/v1`, provider voice identifier `federation_computer`, model `tts-1`, and WAV output. Configure `kayock_voice_url`, `kayock_voice_default_voice`, and `kayock_voice_model` in the private data directory's `settings.json`. Set `kayock_auto_play_enabled: true` only when automatic speaker output is explicitly desired.
- `/voice` provides health, voice discovery, speech submission and local stop controls. Generated audio is retained temporarily under the private data directory. Stopping local playback does not cancel remote synthesis.
- `GET /api/health`, `/api/version` and `/api/capabilities` expose status, version and supported operations. `/lab` provides HTML workflows; JavaScript additionally enables a JSON POST experiment.
- Adapter URLs and timeouts are local configuration, not browser-supplied executable commands. Do not enable inference or supply an approval PIN on behalf of another person. Bootstrap material belongs to the operator; never paste it into a chat, report, or issue.
- SQLite uses WAL on local disk. Stop all workers before taking a filesystem backup or use SQLite's backup API. Fencing a database write does not revoke a side effect already accepted by an external application.

## Evidence and tests

Start with `docs/RELEASE-0.2.0.md` for the stable gate decision and actual-Dot evidence, `docs/ACCEPTANCE.md` for the procedure, and `docs/qualification/` for retained raw outputs. Prior logs describe their named candidates and are not silently promoted to stable evidence.

Install `requirements-dev.txt` into an isolated environment and use `python tools/ordered_suite.py normal`, `reverse` or `random --seed 13073`. Use `python -m pytest --strict-config --strict-markers --collect-only` to check collection. Browser qualification additionally requires Playwright and a Chromium-family executable; `python tools/browser_workflows.py --help` describes the driver. This driver creates its own scratch instance and cannot be pointed at an existing user's application.
