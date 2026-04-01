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

Replace `watchtower.py` with your actual entrypoint if different.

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

## Configuration

You may want to configure:

* watchlist symbols
* refresh rates
* scoring weights
* RSI / volatility thresholds
* LLM model + timing
* exchange settings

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
