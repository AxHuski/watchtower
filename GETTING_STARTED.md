# Get WATCHTOWER running

This guide installs WATCHTOWER as either a standalone Kraken market monitor or a read-only display
for a separate WRAITH installation. WRAITH is optional. WATCHTOWER does not need exchange
credentials and does not submit orders.

## Deployment status

| Target | Status | Notes |
| --- | --- | --- |
| Windows 10/11, Python 3.11+ | Installation helper provided | Final desktop acceptance test pending |
| Linux x86-64, Python 3.11–3.13 | CI verified | Use the cross-platform commands below |
| macOS, Python 3.11+ | Expected to work | Needs a real-host acceptance test |
| Linux ARM64 / Raspberry Pi-class host | Expected to work | Package availability and terminal performance must be checked |
| SSH/headless host | Supported with an interactive terminal | Use `tmux` or `screen` so the TUI retains a TTY |
| Docker/container | Not packaged yet | TTY, networking, and local Ollama routing still need a tested image |

“Expected to work” is not the same as certified. Run the doctor and acceptance checklist on every
new platform before relying on it.

## 1. Get the source

```bash
git clone https://github.com/AxHuski/watchtower.git
cd watchtower
```

For a WRAITH-linked installation, keep the repositories beside each other:

```text
TradingBots/
  watchtower/
  wraith-v3/
```

Do not place one repository inside the other.

## 2. Create an isolated Python environment

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

The existing Windows helper performs the same installation and verification:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install.ps1
```

### Linux or macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

## 3. Diagnose the host

Run the local-only checks first:

```bash
python scripts/doctor.py
```

Then check Kraken and the optional Ollama endpoint:

```bash
python scripts/doctor.py --network
```

Ollama being unavailable is a warning, not a WATCHTOWER startup failure. A missing runtime
dependency, invalid environment value, or unreachable Kraken endpoint is an error.

## 4. Run standalone WATCHTOWER

Any of these starts the standalone market monitor:

```bash
watchtower
```

```bash
python watchtower.py
```

```bash
python scripts/run.py
```

With no `WATCHTOWER_WRAITH_STATUS` value, the WRAITH panel remains quietly `not_configured` and the
rest of WATCHTOWER continues normally.

## 5. Optional Ollama commentary

Ollama is not required for market monitoring. Its default endpoint is:

```text
http://127.0.0.1:11434
```

To point at another host:

### Windows PowerShell

```powershell
$env:WATCHTOWER_OLLAMA_HOST = "http://192.168.1.50:11434"
```

### Linux or macOS

```bash
export WATCHTOWER_OLLAMA_HOST="http://192.168.1.50:11434"
```

Do not expose an unauthenticated Ollama endpoint to the public internet.

## 6. Optional WRAITH status panel

First refresh WRAITH’s Phase 10 status using the WRAITH repository instructions. Then launch with
the sibling repository path:

```bash
python scripts/run.py --wraith-root ../wraith-v3
```

Or configure the snapshot directly:

### Windows PowerShell

```powershell
$env:WATCHTOWER_WRAITH_STATUS = "C:\TradingBots\wraith-v3\reports\phase10_watchtower\snapshot.json"
python watchtower.py
```

### Linux or macOS

```bash
export WATCHTOWER_WRAITH_STATUS="$PWD/../wraith-v3/reports/phase10_watchtower/snapshot.json"
python watchtower.py
```

For a deployment where WRAITH is mandatory, verify it explicitly:

```bash
python scripts/doctor.py --require-wraith
```

WATCHTOWER reads this file but never writes to it. Missing, malformed, tampered, future-dated, or
expired snapshots fail closed in the WRAITH panel without stopping standalone market monitoring.

## 7. Headless or dedicated host

WATCHTOWER is a terminal UI and needs an interactive TTY. On a remote Linux host, use `tmux`:

```bash
tmux new -s watchtower
source .venv/bin/activate
python scripts/run.py --wraith-root ../wraith-v3
```

Detach with `Ctrl+B`, then `D`; reconnect with `tmux attach -t watchtower`. Do not configure it as
a conventional background service without a terminal layer.

## 8. Acceptance checklist

- `python scripts/doctor.py --network` reports no errors.
- `python -m unittest discover -p "test_*.py" -v` passes.
- Standalone WATCHTOWER opens with WRAITH shown as `not_configured`.
- Kraken prices populate and reconnect after a temporary network interruption.
- WATCHTOWER remains usable when Ollama is stopped.
- A fresh WRAITH snapshot displays its verified status.
- A deliberately expired test snapshot displays `snapshot_stale`.
- Restarting WATCHTOWER does not alter the WRAITH snapshot file.

## Updating safely

Stop WATCHTOWER, activate its environment, and then run:

```bash
git pull --ff-only
python -m pip install -e .
python scripts/doctor.py
python -m unittest discover -p "test_*.py" -v
```

Review release notes before updating a production or dedicated monitoring host.
