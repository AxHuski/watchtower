---

# WATCHTOWER

WATCHTOWER is a terminal-style crypto market monitor built for high-signal visual awareness.

WATCHTOWER was originally designed to be a personal, aesthetically pleasing, and functional market watcher for my office. 

It combines a live Textual/Rich interface, Kraken market data, ranked movers, watchlists, and optional local LLM integration to create a system that feels more like an operator console than a typical dashboard.

---

## Features

* Terminal UI powered by Textual + Rich
* Live market data via Kraken (ccxt)
* Ranked movers with stable scoring
* Watchlist-focused monitoring
* Volatility + momentum awareness
* Event-style signal surfacing
* Read-only WRAITH operational status panel (optional)
* ASCII / terminal-native visuals
* Optional local LLM integration (Ollama)
* Keyboard-driven workflow

---

## Philosophy

WATCHTOWER is not a trading platform.

It is a market awareness system designed to:

* surface movement fast
* highlight what matters
* reduce noise
* keep everything readable in a terminal
* assist human decision-making, not replace it

---

## Stack

* Python
* Textual
* Rich
* ccxt (Kraken)
* aiohttp
* asyncio
* Ollama (optional)

---

## Installation

For platform-specific installation, diagnostics, standalone use, WRAITH integration, and the
deployment acceptance checklist, see **[GETTING_STARTED.md](GETTING_STARTED.md)**.

### 1. Clone the repo

```bash
git clone https://github.com/AxHuski/watchtower.git
cd watchtower
```

### 2. Create virtual environment

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

---

## Running WATCHTOWER

```bash
python watchtower.py
```

---

## Controls

| Key   | Action   |
| ----- | -------- |
| j / k | Navigate |
| Enter | Focus    |
| r     | Reset    |
| s     | Sort     |
| S     | Reverse  |
| f     | Freeze   |
| u     | Universe |
| b     | AI list  |
| c     | Chat     |
| space | Pause    |
| q     | Quit     |

---

## Optional: Ollama

WATCHTOWER can optionally use local LLMs for:

* market summaries
* event commentary
* signal explanations

Install: [https://ollama.com](https://ollama.com)

Default host:

```
http://127.0.0.1:11434
```

---

## Optional: WRAITH operations panel

WATCHTOWER can display a WRAITH Phase 7 through Phase 10 snapshot in a separate operational panel.
Set the snapshot path before launching:

macOS / Linux:

```bash
export WATCHTOWER_WRAITH_STATUS=/absolute/path/to/wraith-v3/reports/phase10_watchtower/snapshot.json
python watchtower.py
```

Windows (PowerShell):

```powershell
$env:WATCHTOWER_WRAITH_STATUS = "C:\absolute\path\to\wraith-v3\reports\phase10_watchtower\snapshot.json"
python watchtower.py
```

The adapter polls every five seconds, verifies the file's schema and content hash, and marks a
missed 20-minute heartbeat as `STRONG`. It rejects snapshots that claim exchange authentication,
order submission, WRAITH mutation, or non-advisory LLM control.

The snapshot committed with the Phase 10 release is historical evidence and has expired. Until
an operator runs WRAITH's `monitor-once` command (or `scripts\refresh-status.ps1` on Windows), the
correct panel state is `snapshot_stale`, not a live `blocked_phase5` heartbeat.

This integration is deliberately one-way: WATCHTOWER only reads the snapshot. WRAITH operational
events do not enter WATCHTOWER's BUY/SELL alert queue, and Ollama cannot send instructions back to
WRAITH.

For a sibling-repository Windows setup, keep WRAITH and WATCHTOWER in separate directories.
WRAITH is currently private, so its WRAITH-specific deployment and scheduler guide is available
only to authorized repository users. WATCHTOWER convenience scripts are available locally:

```powershell
.\scripts\install.ps1
.\scripts\start-with-wraith.ps1 -WraithRoot "C:\TradingBots\wraith-v3"
```

---

## Configuration

You may want to configure:

* watchlist symbols
* refresh rates
* scoring weights
* RSI / volatility thresholds
* LLM model + timing
* exchange settings

Host-specific environment settings:

* `WATCHTOWER_OLLAMA_HOST` — optional Ollama endpoint; defaults to `http://127.0.0.1:11434`
* `WATCHTOWER_WRAITH_STATUS` — optional path to a WRAITH Phase 7–10 snapshot

---

## Project Status

Early public release — actively evolving.

Expect:

* UI changes
* signal tuning
* feature expansion
* stability improvements

---

## Roadmap

* [ ] Better config system
* [ ] Multi-page UI
* [ ] Improved signal explanations
* [ ] Screenshots / demos
* [ ] Packaging cleanup

---

## Disclaimer

This tool is for monitoring and research only.

It does not provide financial advice.

---

## Author

AxHuski
[https://github.com/AxHuski](https://github.com/AxHuski)

---

## License

MIT
