from __future__ import annotations

import asyncio
import json
import math
import os
import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

import aiohttp
import ccxt.async_support as ccxt

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Footer, Static, Input, RichLog

from wraith_bridge import WraithSnapshotReader, WraithStatusView
from watchtower_settings import RuntimeSettings


# ==========================
# CONFIG
# ==========================

BRAND_LEFT = "WATCHTOWER"
BRAND_RIGHT = "@AxHuski"
EXCHANGE_TAG = "KRAKEN-ONLY"

UPDATE_UI_EVERY_SEC = 1.0
REST_POLL_EVERY_SEC = 6.0
WS_RECONNECT_SEC = 3.0
WRAITH_POLL_EVERY_SEC = 5.0

# Ranking stability
SORT_RECALC_SEC = 3.0
SCORE_EMA_ALPHA = 0.22
DEFAULT_SORT_MODE = "score"  # score | volz | move5 | move15 | rsi | symbol
DEFAULT_SORT_DESC = True

# LLM intervals
LLM_HEARTBEAT_EVERY_SEC = 15 * 60  # 15 minutes
LLM_ACTION_COOLDOWN_SEC = 60
HUSKI_CHAT_EVERY_SEC = 16
HUSKI_COOLDOWN_ON_STRONG_ALERT = 18  # Huski only yells on STRONG alerts

# Warm start history
WARMSTART_TIMEFRAME = "1m"
WARMSTART_CANDLES = 120  # ~2 hours

# Ollama
LLM_HEARTBEAT_MODEL = "openhermes:v2.5"
LLM_ACTION_MODEL = "qwen2.5:14b"
HUSKI_MODEL = "openhermes:v2.5"
CHAT_MODEL = "openhermes:v2.5"
AI_BUYLIST_MODEL = "openhermes:v2.5"

# Kraken WS endpoint
KRAKEN_WS_URL = "wss://ws.kraken.com"

WATCHLIST = [
    "BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "ADA/USD",
    "DOT/USD", "LINK/USD", "LTC/USD", "UNI/USD", "XLM/USD",
    "SAND/USD", "ICP/USD", "AVAX/USD", "ATOM/USD", "ALGO/USD",
    "AAVE/USD", "FIL/USD", "NEAR/USD",
]

DISCOVERY_ROWS = 10
NEW_S30M_ROWS = 10
RESEARCH_ROWS = 10
RADAR_TOP = 6
EVENT_ROWS = 12
ALERT_ROWS = 10

RSI_PERIOD = 14

# IMPORTANT thresholds
VOLZ_IMPORTANT = 2.75
MOVE_5M_IMPORTANT = 1.25
RSI_OVERBOUGHT = 75
RSI_OVERSOLD = 25

# Strong alert thresholds (stricter than IMPORTANT)
VOLZ_STRONG = 3.2
MOVE_5M_STRONG = 1.8
RSI_STRONG_OB = 82
RSI_STRONG_OS = 18

# Alert cooldowns (fast dedupe)
ALERT_COOLDOWN_SEC = 40
STRONG_ALERT_COOLDOWN_SEC = 75

# Hard alert spam protection (per-symbol per-side)
ALERT_SIDE_SYMBOL_COOLDOWN_INFO_SEC = 12 * 60
ALERT_SIDE_SYMBOL_COOLDOWN_STRONG_SEC = 6 * 60

# Alert trigger tightening (kills overnight spam)
ALERT_RSI_P5_TRIGGER = 0.35   # require at least this 5m magnitude unless volz trigger
ALERT_RSI_VOLZ_TRIGGER = 2.0  # or at least this volz

# STALE detection
STALE_SYMBOL_SEC = 45.0

# Huski “memory”
HUSKI_MEMORY_LINES = 18

# AI buylist config
AI_BUYLIST_SIZE = 10
AI_BUYLIST_MIN_REFRESH_SEC = 30

# UI border system (Phase 1)
BORDER_MARKET = "cyan"
BORDER_ANALYSIS = "magenta"
BORDER_IMPORTANT = "yellow"
BORDER_ALERT = "red"
BORDER_INFO = "bright_black"

# UI cosmetics
VOLZ_LABELS = [
    (3.5, "VOL:HOT", "red"),
    (2.0, "VOL:UNUSUAL", "magenta"),
    (0.8, "VOL:ACTIVE", "cyan"),
    (-999, "VOL:NORMAL", "dim"),
]

HUSKY_FRAMES = [
    r"(ᵔᴥᵔ)  ",
    r"(ᵔᴥᵔ)ᶻᶻ",
    r"(ᵔᴥᵔ)ﾉ ",
    r"(ᵔᴥᵔ)ง ",
    r"(ᵔᴥᵔ)  ",
    r"(ᵔᴥᵔ)~ ",
]

SORT_MODES = ["score", "volz", "move5", "move15", "rsi", "symbol"]
UNIVERSES = ["WATCHLIST", "AI_BUYS"]

# Watchlist view modes (Phase 1: reduce duplication)
WATCH_VIEWS = ["ALL", "TOP", "VOL", "RSI"]  # filters within the current universe


# ==========================
# Helpers
# ==========================

def now() -> float:
    return time.time()

def fmt_price(x: float) -> str:
    if x >= 1000:
        return f"{x:,.2f}"
    if x >= 1:
        return f"{x:,.4f}"
    return f"{x:.6f}".rstrip("0").rstrip(".")

def fmt_pct(x: float) -> str:
    return f"{x:+.2f}"

def color_pct(x: float) -> str:
    if x >= 0.20:
        return "green"
    if x > 0.00:
        return "bright_green"
    if x <= -0.20:
        return "red"
    if x < 0.00:
        return "bright_red"
    return "dim"

def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def zscore(values: List[float], v: float) -> float:
    if len(values) < 6:
        return 0.0
    mu = statistics.mean(values)
    sd = statistics.pstdev(values)
    if sd <= 1e-9:
        return 0.0
    return (v - mu) / sd

def rsi_from_prices(prices: List[float], period: int = RSI_PERIOD) -> Optional[float]:
    if len(prices) < period + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(-period, 0):
        d = prices[i] - prices[i - 1]
        if d >= 0:
            gains += d
        else:
            losses += -d
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100.0 - (100.0 / (1.0 + rs))

def mini_bar(value: float, width: int = 14, color: str = "cyan") -> Text:
    v = clamp(value, 0.0, 1.0)
    filled = int(round(v * width))
    t = Text()
    if filled > 0:
        t.append("█" * filled, style=color)
    if width - filled > 0:
        t.append("░" * (width - filled), style="dim")
    return t

def sparkline(values: List[float], width: int = 18) -> str:
    if not values:
        return ""
    vals = values[-width:]
    lo = min(vals)
    hi = max(vals)
    if hi - lo < 1e-9:
        return "▁" * len(vals)
    blocks = "▁▂▃▄▅▆▇█"
    out = []
    for v in vals:
        n = int((v - lo) / (hi - lo) * (len(blocks) - 1))
        out.append(blocks[n])
    return "".join(out)

def volz_to_label(vz: float) -> Tuple[str, str]:
    for thr, label, style in VOLZ_LABELS:
        if vz >= thr:
            return label, style
    return "VOL:NORMAL", "dim"

def pct_cell(v: Optional[float]) -> Text:
    if v is None:
        return Text("·", style="dim")
    return Text(fmt_pct(v), style=color_pct(v))

def safe_f(v: Optional[float], default: float = 0.0) -> float:
    return default if v is None else float(v)

def parse_symbols_from_text(text: str, allowed: List[str]) -> List[str]:
    allowed_set = set(allowed)
    out: List[str] = []
    for tok in text.replace(",", " ").replace("|", " ").split():
        tok = tok.strip().upper()
        if not tok or "/" not in tok:
            continue
        if tok in allowed_set and tok not in out:
            out.append(tok)
    return out


# ==========================
# Data model
# ==========================

@dataclass
class Tick:
    ts: float
    last: float
    vol24h: float

class Series:
    def __init__(self, maxlen: int = 6000):
        self.data: Deque[Tick] = deque(maxlen=maxlen)
        self.first_seen: Optional[float] = None
        self.last_ts_seen: float = 0.0

    def push(self, last: float, vol24h: float, ts: Optional[float] = None) -> None:
        t = ts or now()
        if self.first_seen is None:
            self.first_seen = t
        self.data.append(Tick(t, last, vol24h))
        self.last_ts_seen = t

    def last(self) -> Optional[Tick]:
        return self.data[-1] if self.data else None

    def _price_at_or_before(self, ts_target: float) -> Optional[float]:
        for tick in reversed(self.data):
            if tick.ts <= ts_target:
                return tick.last
        return None

    def pct_change(self, seconds: float) -> Optional[float]:
        lt = self.last()
        if not lt:
            return None
        prev = self._price_at_or_before(lt.ts - seconds)
        if prev is None or prev <= 0:
            return None
        return (lt.last / prev - 1.0) * 100.0

    def recent_prices(self, seconds: float, max_points: int = 64) -> List[float]:
        lt = self.last()
        if not lt:
            return []
        cutoff = lt.ts - seconds
        pts = [t.last for t in self.data if t.ts >= cutoff]
        if len(pts) > max_points:
            step = max(1, len(pts) // max_points)
            pts = pts[::step]
        return pts

    def rsi(self, seconds_window: float = 60 * 20) -> Optional[float]:
        prices = self.recent_prices(seconds_window, max_points=RSI_PERIOD + 40)
        return rsi_from_prices(prices, RSI_PERIOD)


# ==========================
# Kraken feed (WS-first, REST fallback) + warmstart
# ==========================

class KrakenFeed:
    """
    Kraken WS expects wsname pairs like 'XBT/USD', not ids like 'XXBTZUSD' or altnames like 'XBTUSD'.
    """

    def __init__(self, symbols: List[str]) -> None:
        self.symbols = symbols
        self.series: Dict[str, Series] = {s: Series() for s in symbols}

        self.ws_ok = False
        self.last_ws_msg = 0.0
        self.last_rest_poll = 0.0

        self.exchange = ccxt.kraken({"enableRateLimit": True})
        self._session: Optional[aiohttp.ClientSession] = None

        self.sym_to_wsname: Dict[str, str] = {}
        self.wsname_to_sym: Dict[str, str] = {}

        self.tick_version: int = 0

    async def ainit(self) -> None:
        await self.exchange.load_markets()

        for sym in self.symbols:
            m = self.exchange.markets.get(sym) or {}
            info = (m.get("info") or {}) if isinstance(m, dict) else {}
            wsname = info.get("wsname")

            if not wsname:
                base = (m.get("base") or "").upper()
                quote = (m.get("quote") or "").upper()
                if base == "BTC":
                    base = "XBT"
                wsname = f"{base}/{quote}" if base and quote else None

            if wsname:
                self.sym_to_wsname[sym] = wsname
                self.wsname_to_sym[wsname] = sym

        self._session = aiohttp.ClientSession()

    async def aclose(self) -> None:
        try:
            if self._session:
                await self._session.close()
        finally:
            self._session = None
        try:
            await self.exchange.close()
        except Exception:
            pass

    async def warmstart_ohlcv(self, event_cb, timeframe: str = WARMSTART_TIMEFRAME, limit: int = WARMSTART_CANDLES) -> None:
        await event_cb(f"SYSTEM: warmstart OHLCV ({timeframe}, {limit} candles) …")
        ok = 0
        for sym in self.symbols:
            try:
                ohlcv = await self.exchange.fetch_ohlcv(sym, timeframe=timeframe, limit=limit)
                if not ohlcv:
                    continue
                ser = self.series[sym]
                for row in ohlcv:
                    ts_s = (row[0] / 1000.0) if row and row[0] else None
                    close = row[4]
                    if ts_s and close:
                        ser.push(float(close), 0.0, ts=ts_s)
                        self.tick_version += 1
                ok += 1
            except Exception:
                continue

        await event_cb(f"SYSTEM: warmstart complete ({ok}/{len(self.symbols)} symbols).")

        try:
            tickers = await self.exchange.fetch_tickers(self.symbols)
            t = now()
            for sym, info in tickers.items():
                last = info.get("last")
                base_vol = info.get("baseVolume") or 0.0
                if last is None:
                    continue
                self.series[sym].push(float(last), float(base_vol), ts=t)
                self.tick_version += 1
            await event_cb("SYSTEM: warmstart tickers seeded (last + 24h vol).")
        except Exception as e:
            await event_cb(f"WARN: warmstart tickers failed: {type(e).__name__}")

    async def rest_poll_once(self) -> None:
        tickers = await self.exchange.fetch_tickers(self.symbols)
        t = now()
        for sym, info in tickers.items():
            last = info.get("last")
            base_vol = info.get("baseVolume") or 0.0
            if last is None:
                continue
            self.series[sym].push(float(last), float(base_vol), ts=t)
            self.tick_version += 1
        self.last_rest_poll = t

    async def ws_loop(self, event_cb) -> None:
        assert self._session is not None, "Call ainit() first"

        pairs = [self.sym_to_wsname.get(s) for s in self.symbols]
        pairs = [p for p in pairs if p]

        if not pairs:
            await event_cb("WARN: WS: no wsname pairs mapped; REST only.")
            self.ws_ok = False
            return

        await event_cb(f"WS: subscribing wsname pairs ({len(pairs)}): " + ", ".join(pairs))

        while True:
            try:
                self.ws_ok = False
                await event_cb("WS: connecting…")

                async with self._session.ws_connect(KRAKEN_WS_URL, heartbeat=15) as ws:
                    sub = {"event": "subscribe", "pair": pairs, "subscription": {"name": "ticker"}}
                    await ws.send_str(json.dumps(sub))
                    await event_cb(f"WS: subscribe sent ({len(pairs)} pairs).")

                    seen_sub_ok = False
                    subbed_pairs: set[str] = set()

                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
                            continue

                        self.last_ws_msg = now()

                        try:
                            data = json.loads(msg.data)
                        except Exception:
                            continue

                        if isinstance(data, dict) and "event" in data:
                            ev = data.get("event")

                            if ev == "systemStatus":
                                status = data.get("status")
                                ver = data.get("version")
                                await event_cb(f"WS: systemStatus status={status} v={ver}")

                            elif ev == "subscriptionStatus":
                                status = data.get("status")
                                sub_name = (data.get("subscription") or {}).get("name")
                                pair = data.get("pair")
                                err = data.get("errorMessage")

                                if status == "subscribed":
                                    seen_sub_ok = True
                                    if pair and pair not in subbed_pairs:
                                        subbed_pairs.add(pair)
                                        await event_cb(f"WS: subscriptionStatus ✓ name={sub_name} pair={pair}")
                                else:
                                    await event_cb(f"WARN: WS: subscriptionStatus status={status} name={sub_name} pair={pair} err={err}")

                            if seen_sub_ok and not self.ws_ok:
                                self.ws_ok = True
                                await event_cb("WS: subscribed ✓ (streaming)")

                            continue

                        if isinstance(data, list) and len(data) >= 4 and data[-1] == "ticker":
                            ws_pair = data[2]
                            payload = data[1]
                            c = payload.get("c")
                            v = payload.get("v")
                            if not c:
                                continue

                            last = float(c[0])
                            vol24h = float(v[1]) if v and len(v) > 1 else 0.0

                            sym = self.wsname_to_sym.get(ws_pair)
                            if not sym:
                                continue

                            self.series[sym].push(last, vol24h)
                            self.tick_version += 1
                            self.ws_ok = True

            except Exception as e:
                await event_cb(f"WARN: WS error: {type(e).__name__} {e}")

            self.ws_ok = False
            await event_cb(f"WARN: WS down → REST fallback armed. Reconnect in {WS_RECONNECT_SEC}s")
            await asyncio.sleep(WS_RECONNECT_SEC)


# ==========================
# Ollama client
# ==========================

class OllamaClient:
    def __init__(self, host: str):
        self.host = host.rstrip("/")
        self._session: Optional[aiohttp.ClientSession] = None
        self._locks: Dict[str, asyncio.Lock] = {}

    async def ainit(self):
        timeout = aiohttp.ClientTimeout(total=120, connect=10, sock_read=110)
        self._session = aiohttp.ClientSession(timeout=timeout)

    async def aclose(self):
        if self._session:
            await self._session.close()
        self._session = None

    async def generate(self, model: str, prompt: str, temperature: float = 0.45) -> str:
        assert self._session is not None, "Call ainit() first"
        url = f"{self.host}/api/generate"

        lock = self._locks.get(model)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[model] = lock

        async with lock:
            last_err: Optional[Exception] = None
            for attempt in range(1, 4):
                try:
                    payload = {
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "options": {
                            "temperature": temperature,
                            "top_p": 0.9,
                            "num_ctx": 4096,
                            "num_predict": 220,
                        },
                    }
                    async with self._session.post(url, json=payload) as r:
                        if r.status != 200:
                            txt = await r.text()
                            raise RuntimeError(f"HTTP {r.status}: {txt[:200]}")
                        data = await r.json()
                        return (data.get("response") or "").strip()
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as e:
                    last_err = e
                    await asyncio.sleep(0.8 * attempt)
                    continue
            raise RuntimeError(f"Ollama failed after retries: {last_err}")


# ==========================
# UI Box (with simple dirty-update)
# ==========================

class Box(Static):
    def __init__(self, title: str, border_style: str = "cyan", *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.title = title
        self.border_style = border_style
        self._content = Text("…", style="dim")
        self._last_fingerprint: Optional[str] = None

    def render(self):
        content = self._content if self._content is not None else Text("", style="dim")
        # Slightly “calmer” default padding; keep your tight look
        return Panel(content, title=self.title, border_style=self.border_style, padding=(0, 1))

    def update_content(self, content):
        # Very cheap “dirty render”: fingerprint the string form.
        # If it didn't change, skip refresh to reduce CPU.
        try:
            fp = str(content)
        except Exception:
            fp = repr(content)

        if fp == self._last_fingerprint:
            return

        self._last_fingerprint = fp
        self._content = content
        self.refresh(layout=True)


# ==========================
# Alerts (BUY/SELL only panel)
# ==========================

@dataclass
class Alert:
    ts: float
    side: str            # "BUY" | "SELL"
    strength: str        # "INFO" | "STRONG"
    symbol: str
    title: str
    reason: str          # short one-line reason for the panel
    detail: str          # longer detail (event feed / huski)
    key: str


# ==========================
# Huski Chat Modal
# ==========================

class HuskiChatScreen(ModalScreen):
    CSS = """
    HuskiChatScreen { align: center middle; }
    #wrap {
        width: 92%;
        height: 92%;
        background: #05070c;
        border: heavy cyan;
        padding: 1 2;
    }
    #chat_log { height: 1fr; border: round #2a2f45; }
    #chat_inp { height: 3; margin-top: 1; }
    """

    def __init__(self, app_ref: "WatchtowerApp"):
        super().__init__()
        self.app_ref = app_ref

    def compose(self) -> ComposeResult:
        yield Container(
            RichLog(id="chat_log", wrap=True, markup=True),
            Input(id="chat_inp", placeholder="Ask Huski about the market… (Enter to send, Esc to close)"),
            id="wrap",
        )

    async def on_mount(self):
        self.chat_log = self.query_one("#chat_log", RichLog)
        self.chat_inp = self.query_one("#chat_inp", Input)
        self.chat_log.write("[b cyan]Huski Chat[/b cyan]  [dim](for fun — not financial advice)[/dim]")
        self.chat_inp.focus()

    async def on_key(self, event):
        if event.key == "escape":
            self.app.pop_screen()

    async def on_input_submitted(self, event: Input.Submitted):
        q = (event.value or "").strip()
        if not q:
            return
        self.chat_inp.value = ""
        self.chat_log.write(f"[b magenta]You:[/b magenta] {q}")
        self.chat_log.write("[dim]Huski is thinking…[/dim]")
        asyncio.create_task(self._answer(q))

    async def _answer(self, q: str):
        try:
            snapshot = self.app_ref.make_market_snapshot(
                focus=self.app_ref.focus_symbol or self.app_ref._selected_symbol() or "BTC/USD"
            )

            prompt = (
                "You are Huski: a snarky husky mascot inside a crypto terminal.\n"
                "Be witty and blunt, but also useful.\n"
                "No hype, no guarantees. Mention risk when giving ideas.\n"
                "Keep responses to 6–10 lines max.\n\n"
                f"TERMINAL SNAPSHOT:\n{snapshot}\n\n"
                f"USER: {q}\n\n"
                "Answer as Huski:"
            )

            a = await self.app_ref.ollama.generate(CHAT_MODEL, prompt, temperature=0.6)
            a = a.strip().replace("\n\n", "\n")
            self.chat_log.write(f"[b green]Huski:[/b green] {a}")

        except Exception as e:
            self.chat_log.write(f"[b red]Error:[/b red] {type(e).__name__}: {e}")


# ==========================
# App
# ==========================

class WatchtowerApp(App):
    CSS = """
    Screen { background: #05070c; }
    #root { height: 100%; width: 100%; padding: 0 1; }

    #header_row { height: 6; width: 100%; }
    #header_left  { width: 1fr; }
    #header_huski { width: 40%; min-width: 44; }

    #main { height: 1fr; width: 100%; }
    .col { height: 100%; }

    #col_left { width: 38%; }
    #col_mid  { width: 42%; }
    #col_right{ width: 20%; }

    /* Make event feed the “tall” panel in the right column */
    #event_feed { height: 1fr; }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("space", "toggle_pause", "Pause"),
        ("j", "down", "Down"),
        ("k", "up", "Up"),
        ("enter", "lock_focus", "Lock Focus"),
        ("r", "reset_focus", "Reset Focus"),
        ("s", "cycle_sort", "Sort"),
        ("S", "toggle_sort_dir", "SortDir"),
        ("f", "toggle_freeze", "Freeze"),
        ("u", "toggle_universe", "Universe"),
        ("b", "refresh_buys", "AI Buys"),
        ("c", "open_chat", "Chat"),
        ("l", "toggle_low_cpu", "LowCPU"),
        ("g", "toggle_strict_alerts", "StrictAlerts"),
        ("a", "ack_alerts", "AckAlerts"),
        ("d", "cycle_watch_view", "View"),
        ("h", "help", "Help"),
    ]

    paused = reactive(False)
    focus_symbol: reactive[Optional[str]] = reactive(None)

    def __init__(self, settings: Optional[RuntimeSettings] = None):
        super().__init__()
        self.settings = settings or RuntimeSettings.from_env(os.environ)
        self.feed = KrakenFeed(WATCHLIST)
        self.ollama = OllamaClient(self.settings.ollama_host)
        self.wraith_reader = WraithSnapshotReader(self.settings.wraith_status_path)
        self.wraith_status: WraithStatusView = self.wraith_reader.read()
        self._last_wraith_fingerprint = ""

        self.events: Deque[str] = deque(maxlen=500)

        self.last_action_llm_ts = 0.0
        self.last_heartbeat_llm_ts = 0.0
        self.last_huski_ts = 0.0
        self.last_huski_yell_ts = 0.0

        self.last_action_text = "No IMPORTANT actions yet."
        self.last_heartbeat_text = "Waiting for first heartbeat…"
        self.huski_text = "Huski: booting up…"

        self._ui_task: Optional[asyncio.Task] = None
        self._ws_task: Optional[asyncio.Task] = None
        self._poll_task: Optional[asyncio.Task] = None
        self._llm_task: Optional[asyncio.Task] = None
        self._huski_task: Optional[asyncio.Task] = None
        self._wraith_task: Optional[asyncio.Task] = None

        self._locked = False
        self.selected_symbol: Optional[str] = WATCHLIST[0] if WATCHLIST else None

        self.sort_mode = DEFAULT_SORT_MODE
        self.sort_desc = DEFAULT_SORT_DESC
        self.order_frozen = False
        self._last_rank_ts = 0.0

        # Watchlist view mode (Phase 1)
        self.watch_view = "ALL"

        # EMA cache
        self.ema_score: Dict[str, float] = {s: 0.0 for s in WATCHLIST}
        self.ema_volz: Dict[str, float] = {s: 0.0 for s in WATCHLIST}
        self.ema_move5: Dict[str, float] = {s: 0.0 for s in WATCHLIST}
        self.ema_move15: Dict[str, float] = {s: 0.0 for s in WATCHLIST}
        self.ema_rsi: Dict[str, float] = {s: 50.0 for s in WATCHLIST}

        self._display_order: List[str] = list(WATCHLIST)

        self.universe_mode = "WATCHLIST"
        self.ai_buylist: List[str] = []
        self.ai_buylist_reason: str = "AI list not generated yet. Press b."
        self._last_ai_buy_refresh = 0.0

        # Huski animation + memory
        self.huski_memory: Deque[str] = deque(maxlen=HUSKI_MEMORY_LINES)
        self._huski_frame_i = 0
        self._huski_mode = 0
        self._huski_last_frame_ts = 0.0
        self._huski_last_text_seen = ""

        # Alerts (BUY/SELL only)
        self.alerts: Deque[Alert] = deque(maxlen=250)
        self._alert_last_ts: Dict[str, float] = {}
        self._strong_alert_last_ts: Dict[str, float] = {}
        self._side_symbol_last_ts: Dict[str, float] = {}  # hard spam limiter

        # Perf caches
        self._last_tick_version_seen: int = -1
        self.metrics: Dict[str, Dict] = {}
        self._spark_cache: Dict[Tuple[str, int], str] = {}
        self._spark_cache_ts: Dict[Tuple[str, int], float] = {}

        # Low CPU mode
        self.low_cpu = False

        # Strict alerts toggle (kills RSI-only noise)
        self.strict_alerts = True

        # Dirty render flags
        self._last_render_tick_version = -1
        self._last_full_render_ts = 0.0

    # ---------- lifecycle ----------

    async def on_mount(self):
        self.push_event_sync("SYSTEM: boot…")
        await self.feed.ainit()
        await self.ollama.ainit()

        await self.feed.warmstart_ohlcv(self.push_event)

        self._ui_task = asyncio.create_task(self.ui_loop())
        self._ws_task = asyncio.create_task(self.feed.ws_loop(self.push_event))
        self._poll_task = asyncio.create_task(self.rest_poll_fallback_loop())
        self._llm_task = asyncio.create_task(self.llm_loop())
        self._huski_task = asyncio.create_task(self.huski_loop())
        self._wraith_task = asyncio.create_task(self.wraith_loop())

        self.push_event_sync("SYSTEM: loops started (ui/ws/rest/llm/huski/wraith)")

    async def on_unmount(self):
        for t in (
            self._ui_task,
            self._ws_task,
            self._poll_task,
            self._llm_task,
            self._huski_task,
            self._wraith_task,
        ):
            if t:
                t.cancel()
        await self.feed.aclose()
        await self.ollama.aclose()

    # ---------- layout ----------

    def compose(self) -> ComposeResult:
        # Header
        self.header_left = Box("", BORDER_ANALYSIS, id="header_left")
        self.header_huski = Box("Huski", BORDER_INFO, id="header_huski")

        # Left column
        self.watch_box = Box("Watchlist", BORDER_MARKET)
        self.research_box = Box("Research Bay", BORDER_ANALYSIS)

        # Mid column
        # Discovery becomes a “ladder” (not a duplicate table)
        self.discovery_box = Box("Discovery Ladder", BORDER_MARKET)
        self.new_box = Box("NEW ≤30m (detected this run)", BORDER_INFO)
        self.heatmap_box = Box("Heatmap (15m)", BORDER_INFO)
        self.focus_box = Box("Focus (compact + meters + multi-TF)", "green")

        # Right column: clear hierarchy (Phase 1)
        self.wraith_box = Box("WRAITH (read-only operations)", BORDER_INFO)
        self.llm_action_box = Box("LLM Action Console (IMPORTANT)", BORDER_IMPORTANT)
        self.alerts_box = Box("Alerts (BUY/SELL only)", BORDER_ALERT)
        self.pulse_box = Box("Pulse (regime + breadth)", BORDER_MARKET)
        self.radar_box = Box("Radar (why it’s hot)", BORDER_ANALYSIS)
        self.llm_heartbeat_box = Box("LLM Heartbeat (15m)", BORDER_INFO)
        self.event_box = Box("Event Feed (signals)", BORDER_MARKET, id="event_feed")

        yield Container(
            Horizontal(self.header_left, self.header_huski, id="header_row"),
            Horizontal(
                Vertical(self.watch_box, self.research_box, id="col_left", classes="col"),
                Vertical(self.discovery_box, self.focus_box, self.new_box, self.heatmap_box, id="col_mid", classes="col"),
                Vertical(
                    self.wraith_box,
                    self.llm_action_box,
                    self.alerts_box,
                    self.pulse_box,
                    self.radar_box,
                    self.llm_heartbeat_box,
                    self.event_box,
                    id="col_right",
                    classes="col",
                ),
                id="main",
            ),
            Footer(),
            id="root",
        )

    # ---------- input/actions ----------

    def action_toggle_pause(self):
        self.paused = not self.paused
        self.push_event_sync(f"SYSTEM: {'Paused' if self.paused else 'Resumed'}.")

    def action_toggle_low_cpu(self):
        self.low_cpu = not self.low_cpu
        self.push_event_sync(f"SYSTEM: low_cpu={'ON' if self.low_cpu else 'OFF'} (reduces LLM + render work).")

    def action_toggle_strict_alerts(self):
        self.strict_alerts = not self.strict_alerts
        self.push_event_sync(f"SYSTEM: strict_alerts={'ON' if self.strict_alerts else 'OFF'} (RSI needs trigger).")

    def action_ack_alerts(self):
        n = len(self.alerts)
        self.alerts.clear()
        self.push_event_sync(f"SYSTEM: acknowledged alerts (cleared {n}).")

    def action_cycle_watch_view(self):
        i = WATCH_VIEWS.index(self.watch_view) if self.watch_view in WATCH_VIEWS else 0
        self.watch_view = WATCH_VIEWS[(i + 1) % len(WATCH_VIEWS)]
        self.push_event_sync(f"SYSTEM: watch view → {self.watch_view}")

    def action_down(self):
        self._move_selection(+1)

    def action_up(self):
        self._move_selection(-1)

    def action_lock_focus(self):
        sym = self._selected_symbol()
        if sym:
            self.focus_symbol = sym
            self._locked = True
            self.push_event_sync(f"IMPORTANT: focus locked → {sym}")

    def action_reset_focus(self):
        self.focus_symbol = None
        self._locked = False
        self.push_event_sync("SYSTEM: focus reset.")

    def action_cycle_sort(self):
        i = SORT_MODES.index(self.sort_mode) if self.sort_mode in SORT_MODES else 0
        self.sort_mode = SORT_MODES[(i + 1) % len(SORT_MODES)]
        self.push_event_sync(f"SYSTEM: sort mode → {self.sort_mode}")

    def action_toggle_sort_dir(self):
        self.sort_desc = not self.sort_desc
        self.push_event_sync(f"SYSTEM: sort dir → {'DESC' if self.sort_desc else 'ASC'}")

    def action_toggle_freeze(self):
        self.order_frozen = not self.order_frozen
        self.push_event_sync(f"SYSTEM: order {'FROZEN' if self.order_frozen else 'LIVE'}")

    def action_toggle_universe(self):
        i = UNIVERSES.index(self.universe_mode) if self.universe_mode in UNIVERSES else 0
        self.universe_mode = UNIVERSES[(i + 1) % len(UNIVERSES)]
        if self.universe_mode == "AI_BUYS" and not self.ai_buylist:
            self.push_event_sync("SYSTEM: AI buys empty → press b to generate.")
        self.push_event_sync(f"SYSTEM: universe → {self.universe_mode}")

        u = self._current_universe()
        if u and (self.selected_symbol not in u):
            self.selected_symbol = u[0]

    def action_refresh_buys(self):
        asyncio.create_task(self._refresh_ai_buylist())

    def action_open_chat(self):
        self.push_screen(HuskiChatScreen(self))

    def action_help(self):
        self.push_event_sync(
            "HELP: j/k move | Enter lock focus | r reset | s sort | S dir | f freeze | u universe | b AI buys | d view | c chat | g strict | a ack | l low_cpu | space pause | q quit"
        )

    # ---------- selection mechanics ----------

    def _selected_symbol(self) -> Optional[str]:
        if self.selected_symbol in WATCHLIST or (self.selected_symbol in (self.ai_buylist or [])):
            return self.selected_symbol
        u = self._current_universe()
        self.selected_symbol = u[0] if u else None
        return self.selected_symbol

    def _move_selection(self, delta: int) -> None:
        order = self._display_order or self._current_universe()
        if not order:
            return
        cur = self._selected_symbol()
        if cur not in order:
            self.selected_symbol = order[0]
            return
        i = order.index(cur)
        self.selected_symbol = order[(i + delta) % len(order)]

    # ---------- logging ----------

    async def push_event(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.events.appendleft(f"{ts}  {msg}")

    def push_event_sync(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.events.appendleft(f"{ts}  {msg}")

    # ==========================
    # Loops
    # ==========================

    async def wraith_loop(self):
        while True:
            try:
                status = self.wraith_reader.read()
                self.wraith_status = status
                if status.fingerprint != self._last_wraith_fingerprint:
                    self._last_wraith_fingerprint = status.fingerprint
                    await self.push_event(
                        f"WRAITH[{status.severity}]: {status.status} — {status.reason}"
                    )
                await asyncio.sleep(WRAITH_POLL_EVERY_SEC)
            except asyncio.CancelledError:
                return
            except Exception as e:
                await self.push_event(
                    f"WARN: WRAITH bridge error: {type(e).__name__} {e}"
                )
                await asyncio.sleep(WRAITH_POLL_EVERY_SEC)

    async def rest_poll_fallback_loop(self):
        while True:
            try:
                if self.paused:
                    await asyncio.sleep(0.25)
                    continue

                ws_fresh = self.feed.ws_ok and (now() - self.feed.last_ws_msg) < 10.0
                if not ws_fresh:
                    await self.push_event("WARN: WS stale → polling REST…")
                    await self.feed.rest_poll_once()

                await asyncio.sleep(REST_POLL_EVERY_SEC)

            except asyncio.CancelledError:
                return
            except Exception as e:
                await self.push_event(f"WARN: REST polling error: {type(e).__name__} {e}")
                await asyncio.sleep(REST_POLL_EVERY_SEC)

    async def llm_loop(self):
        while True:
            try:
                if self.paused:
                    await asyncio.sleep(0.25)
                    continue

                heartbeat_every = LLM_HEARTBEAT_EVERY_SEC * (2 if self.low_cpu else 1)
                action_cooldown = LLM_ACTION_COOLDOWN_SEC * (2 if self.low_cpu else 1)

                t = now()
                if t - self.last_heartbeat_llm_ts >= heartbeat_every:
                    self.last_heartbeat_llm_ts = t
                    asyncio.create_task(self.run_heartbeat_llm())

                important = self.detect_important_signal()
                if important and (t - self.last_action_llm_ts >= action_cooldown):
                    self.last_action_llm_ts = t
                    asyncio.create_task(self.run_action_llm(important))

                await asyncio.sleep(1.0)

            except asyncio.CancelledError:
                return
            except Exception as e:
                await self.push_event(f"WARN: LLM loop error: {type(e).__name__} {e}")
                await asyncio.sleep(2.0)

    async def huski_loop(self):
        # Phase 1: calmer by default (less chatter), still yells on STRONG alerts via _emit_alert
        while True:
            try:
                if self.paused:
                    await asyncio.sleep(0.25)
                    continue

                # Slower baseline chatter to reduce “always moving” feel
                base = 32.0 if not self.low_cpu else 60.0
                chatter_every = max(base, HUSKI_CHAT_EVERY_SEC * (2.6 if self.low_cpu else 2.0))

                t = now()
                if (t - self.last_huski_ts) >= chatter_every:
                    self.last_huski_ts = t
                    asyncio.create_task(self.run_huski_chatter())

                await asyncio.sleep(0.5)

            except asyncio.CancelledError:
                return
            except Exception as e:
                await self.push_event(f"WARN: Huski loop error: {type(e).__name__} {e}")
                await asyncio.sleep(2.0)

    async def ui_loop(self):
        self.push_event_sync("SYSTEM: ui_loop started")
        while True:
            try:
                if not self.paused:
                    self.update_metrics_if_needed()
                    self.update_rankings_if_due()
                    self.update_alerts()

                    # Dirty rendering strategy:
                    tick_changed = (self.feed.tick_version != self._last_render_tick_version)
                    t = now()
                    slow_heartbeat = 2.0 if self.low_cpu else 1.0

                    if tick_changed:
                        self._last_render_tick_version = self.feed.tick_version
                        self._last_full_render_ts = t
                        self.render_all(full=True)
                    else:
                        if (t - self._last_full_render_ts) >= slow_heartbeat:
                            self.render_all(full=False)

                delay = UPDATE_UI_EVERY_SEC * (1.8 if self.low_cpu else 1.0)
                await asyncio.sleep(delay)

            except asyncio.CancelledError:
                return
            except Exception as e:
                self.push_event_sync(f"WARN: UI loop error: {type(e).__name__}: {e}")
                await asyncio.sleep(1.0)

    # ==========================
    # Universe + metrics
    # ==========================

    def _current_universe(self) -> List[str]:
        if self.universe_mode == "AI_BUYS":
            return list(self.ai_buylist)
        return list(WATCHLIST)

    def _is_stale(self, sym: str) -> bool:
        ser = self.feed.series.get(sym)
        if not ser:
            return True
        last_ts = ser.last_ts_seen or 0.0
        if last_ts <= 0:
            return True
        return (now() - last_ts) > STALE_SYMBOL_SEC

    def compute_volz(self, universe: Optional[List[str]] = None) -> Dict[str, float]:
        universe = universe or WATCHLIST
        vols = []
        for s in universe:
            lt = self.feed.series[s].last()
            if lt:
                vols.append(math.log10(max(1e-9, lt.vol24h)))
        out = {}
        for s in universe:
            lt = self.feed.series[s].last()
            if not lt or not vols:
                out[s] = 0.0
            else:
                v = math.log10(max(1e-9, lt.vol24h))
                out[s] = zscore(vols, v)
        return out

    def update_metrics_if_needed(self):
        if self.feed.tick_version == self._last_tick_version_seen:
            return
        self._last_tick_version_seen = self.feed.tick_version

        volz_watch = self.compute_volz(WATCHLIST)

        for s in WATCHLIST:
            ser = self.feed.series[s]
            lt = ser.last()
            if not lt:
                continue

            p1 = ser.pct_change(60)
            p5 = ser.pct_change(5 * 60)
            p15 = ser.pct_change(15 * 60)
            p1h = ser.pct_change(60 * 60)
            p4h = ser.pct_change(4 * 60 * 60)

            rsi = ser.rsi(60 * 20)
            vz = volz_watch.get(s, 0.0)

            self.metrics[s] = {
                "last": lt.last,
                "p1": p1,
                "p5": p5,
                "p15": p15,
                "p1h": p1h,
                "p4h": p4h,
                "rsi": rsi,
                "volz": vz,
                "vol_label": volz_to_label(vz),
                "ts": lt.ts,
                "stale": self._is_stale(s),
                "age": (now() - ser.last_ts_seen) if ser.last_ts_seen else 9999.0,
            }

    def _raw_score(self, sym: str) -> Tuple[float, float, float, float, float]:
        m = self.metrics.get(sym)
        if not m:
            return 0.0, 0.0, 0.0, 0.0, 50.0
        p5 = m.get("p5")
        p15 = m.get("p15")
        r = m.get("rsi")
        vz = float(m.get("volz") or 0.0)

        score = abs(safe_f(p5)) * 1.2 + abs(safe_f(p15)) * 0.8 + max(0.0, vz) * 1.3
        if r is not None and (r >= RSI_OVERBOUGHT or r <= RSI_OVERSOLD):
            score += 1.2
        return score, vz, safe_f(p5), safe_f(p15), (r if r is not None else 50.0)

    def update_rankings_if_due(self) -> None:
        t = now()
        if (t - self._last_rank_ts) < SORT_RECALC_SEC:
            return
        self._last_rank_ts = t

        universe = self._current_universe() or WATCHLIST

        for s in universe:
            raw_score, raw_vz, raw_p5, raw_p15, raw_rsi = self._raw_score(s)
            a = SCORE_EMA_ALPHA
            self.ema_score[s] = (1 - a) * self.ema_score.get(s, 0.0) + a * raw_score
            self.ema_volz[s] = (1 - a) * self.ema_volz.get(s, 0.0) + a * raw_vz
            self.ema_move5[s] = (1 - a) * self.ema_move5.get(s, 0.0) + a * raw_p5
            self.ema_move15[s] = (1 - a) * self.ema_move15.get(s, 0.0) + a * raw_p15
            self.ema_rsi[s] = (1 - a) * self.ema_rsi.get(s, 50.0) + a * raw_rsi

        if self.order_frozen:
            u_set = set(universe)
            self._display_order = [s for s in self._display_order if s in u_set]
            for s in universe:
                if s not in self._display_order:
                    self._display_order.append(s)
            return

        def sort_key(s: str):
            if self.sort_mode == "symbol":
                return s
            if self.sort_mode == "volz":
                return self.ema_volz.get(s, 0.0)
            if self.sort_mode == "move5":
                return self.ema_move5.get(s, 0.0)
            if self.sort_mode == "move15":
                return self.ema_move15.get(s, 0.0)
            if self.sort_mode == "rsi":
                return abs(self.ema_rsi.get(s, 50.0) - 50.0)
            return self.ema_score.get(s, 0.0)

        rev = self.sort_desc
        self._display_order = sorted(universe, key=sort_key, reverse=rev)

        if self.selected_symbol not in self._display_order and self._display_order:
            self.selected_symbol = self._display_order[0]

    # ==========================
    # Alerts (BUY/SELL only) + Huski yells on STRONG only
    # ==========================

    def _emit_alert(self, side: str, strength: str, symbol: str, title: str, reason: str, detail: str, key: str):
        t = now()

        cd = STRONG_ALERT_COOLDOWN_SEC if strength == "STRONG" else ALERT_COOLDOWN_SEC
        last_map = self._strong_alert_last_ts if strength == "STRONG" else self._alert_last_ts
        last = last_map.get(key, 0.0)
        if (t - last) < cd:
            return

        hard_cd = ALERT_SIDE_SYMBOL_COOLDOWN_STRONG_SEC if strength == "STRONG" else ALERT_SIDE_SYMBOL_COOLDOWN_INFO_SEC
        hard_key = f"{side}:{symbol}"
        last_hard = self._side_symbol_last_ts.get(hard_key, 0.0)
        if (t - last_hard) < hard_cd:
            return
        self._side_symbol_last_ts[hard_key] = t

        last_map[key] = t

        self.alerts.appendleft(
            Alert(ts=t, side=side, strength=strength, symbol=symbol, title=title, reason=reason, detail=detail, key=key)
        )

        stamp = time.strftime("%H:%M:%S")
        self.events.appendleft(f"{stamp}  ALERT[{strength} {side}]: {symbol} {title} — {reason}")

        if strength == "STRONG" and (t - self.last_huski_yell_ts) >= HUSKI_COOLDOWN_ON_STRONG_ALERT:
            self.last_huski_yell_ts = t
            asyncio.create_task(self.huski_yell_alert(symbol, f"{side} {title}", detail))

    def _signal_for_symbol(self, s: str) -> Optional[Tuple[str, str, str, str, str, str]]:
        m = self.metrics.get(s)
        if not m:
            return None
        if m.get("stale"):
            return None

        p5 = m.get("p5")
        p15 = m.get("p15")
        rsi = m.get("rsi")
        vz = float(m.get("volz") or 0.0)

        if p5 is None or p15 is None or rsi is None:
            return None

        abs_p5 = abs(p5)
        trigger_ok = (abs_p5 >= ALERT_RSI_P5_TRIGGER) or (vz >= ALERT_RSI_VOLZ_TRIGGER)

        if not self.strict_alerts:
            trigger_ok = True

        if (rsi <= RSI_OVERSOLD) and (p5 < 0) and trigger_ok:
            strength = "STRONG" if (rsi <= RSI_STRONG_OS and abs_p5 >= MOVE_5M_STRONG) else "INFO"
            reason = f"RSI {rsi:.0f} | 5m {p5:+.2f}% | vz {vz:+.2f}"
            detail = f"{s}: RSI oversold; potential bounce/mean-revert. {reason}"
            key = f"RSI_OS:{s}:{strength}"
            return ("BUY", strength, "RSI oversold", reason, detail, key)

        if (rsi >= RSI_OVERBOUGHT) and (p5 > 0) and trigger_ok:
            strength = "STRONG" if (rsi >= RSI_STRONG_OB and abs_p5 >= MOVE_5M_STRONG) else "INFO"
            reason = f"RSI {rsi:.0f} | 5m {p5:+.2f}% | vz {vz:+.2f}"
            detail = f"{s}: RSI overbought; potential fade/mean-revert. {reason}"
            key = f"RSI_OB:{s}:{strength}"
            return ("SELL", strength, "RSI overbought", reason, detail, key)

        if (p5 >= MOVE_5M_IMPORTANT) and (vz >= VOLZ_IMPORTANT) and (p15 >= 0):
            strength = "STRONG" if (p5 >= MOVE_5M_STRONG and vz >= VOLZ_STRONG) else "INFO"
            reason = f"5m {p5:+.2f}% | 15m {p15:+.2f}% | vz {vz:+.2f}"
            detail = f"{s}: momentum+volume confirmation. {reason}"
            key = f"MOMO_UP:{s}:{strength}"
            return ("BUY", strength, "Momentum + volume", reason, detail, key)

        if (p5 <= -MOVE_5M_IMPORTANT) and (vz >= VOLZ_IMPORTANT) and (p15 <= 0):
            strength = "STRONG" if (p5 <= -MOVE_5M_STRONG and vz >= VOLZ_STRONG) else "INFO"
            reason = f"5m {p5:+.2f}% | 15m {p15:+.2f}% | vz {vz:+.2f}"
            detail = f"{s}: dump+volume confirmation. {reason}"
            key = f"MOMO_DN:{s}:{strength}"
            return ("SELL", strength, "Dump + volume", reason, detail, key)

        return None

    def update_alerts(self):
        if not self.metrics:
            return
        for s in WATCHLIST:
            sig = self._signal_for_symbol(s)
            if not sig:
                continue
            side, strength, title, reason, detail, key = sig
            self._emit_alert(side, strength, s, title, reason, detail, key)

    # ==========================
    # Signal logic (IMPORTANT) — for LLM Action Console
    # ==========================

    def detect_important_signal(self) -> Optional[Dict]:
        candidates = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            chg5 = m.get("p5")
            rsi = m.get("rsi")
            vz = float(m.get("volz") or 0.0)

            score = 0.0
            reason = []
            if chg5 is not None and abs(chg5) >= MOVE_5M_IMPORTANT:
                score += abs(chg5)
                reason.append(f"5m {chg5:+.2f}%")
            if vz >= VOLZ_IMPORTANT:
                score += vz * 1.2
                label, _ = volz_to_label(vz)
                reason.append(f"{label.replace('VOL:', 'VOL ')}")
            if rsi is not None and (rsi >= RSI_OVERBOUGHT or rsi <= RSI_OVERSOLD):
                score += 2.0
                reason.append(f"RSI {rsi:.0f}")

            if score > 0:
                candidates.append((score, s, chg5, vz, rsi, reason))

        if not candidates:
            return None

        candidates.sort(reverse=True, key=lambda x: x[0])
        score, s, chg5, vz, rsi, reason = candidates[0]

        label = "CAUTION"
        if rsi is not None and chg5 is not None and rsi >= RSI_OVERBOUGHT and chg5 > 0:
            label = "SELL"
        elif rsi is not None and chg5 is not None and rsi <= RSI_OVERSOLD and chg5 < 0:
            label = "BUY"
        elif chg5 is not None and abs(chg5) >= MOVE_5M_IMPORTANT and vz >= VOLZ_IMPORTANT:
            label = "BUY" if chg5 > 0 else "SELL"

        return {
            "symbol": s,
            "label": label,
            "chg5": chg5,
            "volz": vz,
            "rsi": rsi,
            "reason": "; ".join(reason)[:180],
        }

    # ==========================
    # Rendering
    # ==========================

    def render_all(self, full: bool = True):
        self.render_header()
        self.render_huski()
        self.render_wraith()
        self.render_event_feed()

        if not full:
            self.render_alerts()
            self.render_pulse()
            self.render_llm_panels()
            return

        steps = [
            ("watchlist", self.render_watchlist),
            ("discovery", self.render_discovery_ladder),
            ("focus", self.render_focus),
            ("new_s30m", self.render_new_s30m),
            ("heatmap", self.render_heatmap),
            ("research", self.render_research_bay),
            ("wraith", self.render_wraith),
            ("pulse", self.render_pulse),
            ("alerts", self.render_alerts),
            ("llm_panels", self.render_llm_panels),
            ("radar", self.render_radar),
        ]
        for name, fn in steps:
            try:
                fn()
            except Exception as e:
                self.push_event_sync(f"WARN: render_{name} failed: {type(e).__name__}: {e}")

    def _row_style_for_symbol(self, sym: str) -> Optional[str]:
        sel = self._selected_symbol()
        focus = self.focus_symbol if self._locked else None
        if focus and sym == focus:
            return "bold black on green"
        if sel and sym == sel:
            return "bold black on bright_cyan"
        m = self.metrics.get(sym)
        if m and m.get("stale"):
            return "dim"
        return None

    def _marker_for_symbol(self, sym: str) -> Text:
        sel = self._selected_symbol()
        focus = self.focus_symbol if self._locked else None
        m = self.metrics.get(sym) or {}
        stale = bool(m.get("stale"))
        # Priority: focus > selected > stale
        if focus and sym == focus:
            return Text("◆", style="bold green")
        if sel and sym == sel:
            return Text("▶", style="bold cyan")
        if stale:
            return Text("!", style="dim")
        return Text(" ", style="dim")

    def _compute_regime(self) -> Tuple[str, float, float, float, Optional[float]]:
        # Returns (label, breadth, vol, risk_on, btc_bias)
        pcts = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            v = m.get("p15")
            if v is not None:
                pcts.append(v)

        if not pcts:
            return ("WARMING", 0.0, 0.0, 0.0, None)

        greens = sum(1 for x in pcts if x > 0)
        breadth = greens / max(1, len(pcts))
        vol = statistics.median([abs(x) for x in pcts]) if pcts else 0.0

        alts = []
        for s in WATCHLIST:
            if s.startswith("BTC") or s.startswith("ETH"):
                continue
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            v = m.get("p15")
            if v is not None:
                alts.append(v)
        risk_on = statistics.mean(alts) if alts else 0.0

        btc_bias = self.metrics.get("BTC/USD", {}).get("p15")

        # Simple, stable label (Phase 1)
        if vol < 0.10 and 0.40 <= breadth <= 0.60:
            label = "CHOP"
        else:
            if risk_on >= 0.10 and (btc_bias is None or btc_bias >= -0.10):
                label = "RISK-ON"
            elif risk_on <= -0.10:
                label = "RISK-OFF"
            else:
                label = "MIXED"

        return (label, breadth, vol, risk_on, btc_bias)

    def render_header(self):
        ws_age = (now() - self.feed.last_ws_msg) if self.feed.last_ws_msg else 9999
        ws_fresh = self.feed.ws_ok and ws_age < 10.0
        ws = "WS LIVE" if ws_fresh else ("WS STALE" if self.feed.ws_ok else "REST")
        ws_style = "cyan" if ws_fresh else ("yellow" if self.feed.ws_ok else "yellow")

        paused = "PAUSED" if self.paused else "LIVE"
        paused_style = "yellow" if self.paused else "green"

        selected = self._selected_symbol() or "—"
        focus = self.focus_symbol or "—"
        lock = "LOCK" if self._locked else "SCAN"

        universe = self.universe_mode
        freeze = "FROZEN" if self.order_frozen else "LIVE"
        sortinfo = f"sort={self.sort_mode} {'DESC' if self.sort_desc else 'ASC'} | {freeze}"
        perf = "low_cpu=ON" if self.low_cpu else "low_cpu=OFF"
        strict = "strict=ON" if self.strict_alerts else "strict=OFF"
        view = f"view={self.watch_view}"

        line = Text()
        line.append(f"{BRAND_LEFT}  //  ", style="bold white")
        line.append(f"{BRAND_RIGHT}  ", style="magenta")
        line.append(f"{EXCHANGE_TAG}  ", style="cyan")
        line.append("   ")
        line.append(ws, style=ws_style)
        line.append("  |  ")
        line.append(paused, style=paused_style)
        line.append("  |  ")
        line.append(f"mode={lock}", style="bright_black")
        line.append("  |  ")
        line.append(f"uni={universe}", style="bright_black")
        line.append("  |  ")
        line.append(view, style="bright_black")
        line.append("  |  ")
        line.append(sortinfo, style="bright_black")
        line.append("  |  ")
        line.append(f"sel={selected}", style="bright_black")
        line.append("  |  ")
        line.append(f"focus={focus}", style="bright_black")
        line.append("  |  ")
        line.append(perf, style="bright_black")
        line.append("  |  ")
        line.append(strict, style="bright_black")

        # Tape: keep shorter, cleaner
        ranked = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            p15 = m.get("p15") or 0.0
            p5 = m.get("p5") or 0.0
            vz = float(m.get("volz") or 0.0)
            ranked.append((abs(p15) + abs(p5) * 0.7 + max(0, vz), s, p15, vz))
        ranked.sort(reverse=True, key=lambda x: x[0])

        tape = Text()
        for _, s, p15, vz in ranked[:9]:
            tape.append(f"{s.split('/')[0]} ", style="bold")
            tape.append(f"{fmt_pct(p15)} ", style=color_pct(p15))
            if vz >= 2.0:
                label, style = volz_to_label(vz)
                tape.append(f"{label.replace('VOL:', 'VOL ')} ", style=style)
            tape.append("  ", style="dim")

        # Regime strip (Phase 1)
        reg, breadth, vol, risk_on, btc_bias = self._compute_regime()
        regline = Text("REGIME: ", style="bright_black")
        reg_style = "cyan" if reg == "CHOP" else ("green" if reg == "RISK-ON" else ("red" if reg == "RISK-OFF" else "white"))
        regline.append(reg, style=f"bold {reg_style}")
        regline.append("  |  ", style="bright_black")
        regline.append("breadth ", style="bright_black")
        regline.append(mini_bar(breadth, 14, "cyan"))
        regline.append("  ", style="bright_black")
        regline.append(f"vol {vol:.2f}%", style="magenta")
        regline.append("  |  ", style="bright_black")
        regline.append(f"alts {risk_on:+.2f}%", style=color_pct(risk_on))
        regline.append("  |  ", style="bright_black")
        regline.append("BTC ", style="bright_black")
        if btc_bias is None:
            regline.append("·", style="dim")
        else:
            regline.append(f"{btc_bias:+.2f}%", style=color_pct(btc_bias))

        wsbar = mini_bar(1.0 if ws_fresh else (0.45 if self.feed.ws_ok else 0.25), 16, "cyan" if ws_fresh else "yellow")
        ws_line = Text("WS ", style="bright_black")
        ws_line.append(wsbar)
        ws_line.append(f"  age={ws_age:.1f}s", style="bright_black")
        if self.feed.last_rest_poll:
            ws_line.append(f"  rest={int(now()-self.feed.last_rest_poll)}s", style="bright_black")

        sig = self.detect_important_signal()
        if sig:
            imp = Text("IMPORTANT: ", style="bold yellow")
            imp.append(sig["symbol"], style="bold magenta")
            imp.append("  ", style="dim")
            imp.append(sig["label"], style=("bold green" if sig["label"] == "BUY" else ("bold red" if sig["label"] == "SELL" else "bold yellow")))
            imp.append("  ", style="dim")
            imp.append(sig["reason"][:92], style="white")
        else:
            imp = Text("IMPORTANT: none", style="dim")

        ai_line = None
        if self.universe_mode == "AI_BUYS":
            ai_line = Text(f"AI_BUYS: {self.ai_buylist_reason}", style="bright_black")

        parts = [line, tape, regline, ws_line, imp]
        if ai_line:
            parts.append(ai_line)

        self.header_left.update_content(Group(*parts))

    def render_huski(self):
        # Phase 1: calm animation — frame changes slowly unless text changes or strong alert just happened
        t = now()
        text_changed = (self.huski_text != self._huski_last_text_seen)
        recent_strong = (t - self.last_huski_yell_ts) < 25.0

        frame_interval = 0.9 if recent_strong else 2.2
        if text_changed or (t - self._huski_last_frame_ts) >= frame_interval:
            self._huski_last_frame_ts = t
            self._huski_frame_i = (self._huski_frame_i + 1) % len(HUSKY_FRAMES)

        self._huski_last_text_seen = self.huski_text
        frame = HUSKY_FRAMES[self._huski_frame_i]

        ws_age = (now() - self.feed.last_ws_msg) if self.feed.last_ws_msg else 9999
        ws_fresh = self.feed.ws_ok and ws_age < 10.0
        ws_state = "WS LIVE" if ws_fresh else ("WS STALE" if self.feed.ws_ok else "REST")

        top = Text()
        top.append(frame, style="bold cyan")
        top.append("  ", style="dim")
        top.append(self.huski_text or "Huski: …", style="white")

        sub = Text(
            f"state={ws_state} | model={HUSKI_MODEL} | d view | c chat | b ai buys | f freeze | s sort | g strict | a ack | l low_cpu",
            style="bright_black"
        )

        # Calm by default; pop border when a strong alert happened recently
        self.header_huski.border_style = BORDER_ALERT if recent_strong else BORDER_INFO
        self.header_huski.update_content(Group(top, sub))

    def _get_spark(self, sym: str, seconds: int, width: int = 18) -> str:
        m = self.metrics.get(sym)
        if not m:
            return ""
        ts = float(m.get("ts") or 0.0)
        key = (sym, seconds)
        last_ts = self._spark_cache_ts.get(key, 0.0)
        if ts <= last_ts and key in self._spark_cache:
            return self._spark_cache[key]
        ser = self.feed.series[sym]
        sp = sparkline(ser.recent_prices(seconds, 20), width=width)
        self._spark_cache[key] = sp
        self._spark_cache_ts[key] = ts
        return sp

    def _table_watchlike(self, rows: List[Tuple]) -> Table:
        t = Table(show_header=True, header_style="bold bright_white", expand=True, pad_edge=False)
        t.add_column("", no_wrap=True, width=1)
        t.add_column("Sym", no_wrap=True)
        t.add_column("Last", no_wrap=True, justify="right")
        t.add_column("1m", no_wrap=True, justify="right")
        t.add_column("5m", no_wrap=True, justify="right")
        t.add_column("15m", no_wrap=True, justify="right")
        t.add_column("1h", no_wrap=True, justify="right")
        t.add_column("4h", no_wrap=True, justify="right")
        t.add_column("Vol", no_wrap=True)
        t.add_column("Chart", no_wrap=True)

        for r in rows:
            sym, last, p1, p5, p15, p1h, p4h, vol_label, sp = r
            row_style = self._row_style_for_symbol(sym)
            t.add_row(
                self._marker_for_symbol(sym),
                sym,
                fmt_price(last),
                pct_cell(p1),
                pct_cell(p5),
                pct_cell(p15),
                pct_cell(p1h),
                pct_cell(p4h),
                vol_label,
                sp,
                style=row_style,
            )
        return t

    def _apply_watch_view_filter(self, universe: List[str]) -> List[str]:
        u = list(universe)
        if self.watch_view == "ALL":
            return u

        # Rank helpers
        scored = []
        for s in u:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            vz = float(m.get("volz") or 0.0)
            p5 = m.get("p5") or 0.0
            p15 = m.get("p15") or 0.0
            rsi = m.get("rsi")
            score = abs(p15) + abs(p5) * 0.7 + max(0, vz) * 1.1
            scored.append((s, score, vz, rsi))

        if not scored:
            return u

        if self.watch_view == "TOP":
            scored.sort(key=lambda x: x[1], reverse=True)
            return [s for s, *_ in scored[:14]]
        if self.watch_view == "VOL":
            scored.sort(key=lambda x: x[2], reverse=True)
            return [s for s, *_ in scored[:14]]
        if self.watch_view == "RSI":
            scored.sort(key=lambda x: abs((x[3] or 50.0) - 50.0), reverse=True)
            return [s for s, *_ in scored[:14]]

        return u

    def render_watchlist(self):
        universe = self._current_universe()
        if not universe:
            self.watch_box.update_content(Text("No symbols in current universe.", style="dim"))
            return

        filtered = self._apply_watch_view_filter(universe)
        # Maintain order from display_order, but only for filtered items
        order = [s for s in self._display_order if s in filtered]
        # If filter removed everything, fall back to filtered order
        if not order:
            order = filtered

        rows = []
        for s in order:
            m = self.metrics.get(s)
            if not m:
                continue

            if m.get("stale"):
                vol_label = Text("STALE", style="dim")
                sp = Text("·", style="dim")
            else:
                vz = float(m.get("volz") or 0.0)
                vlabel, vstyle = volz_to_label(vz)
                vol_label = Text(vlabel.replace("VOL:", ""), style=vstyle)
                sp = self._get_spark(s, 15 * 60, 18)

            rows.append((s, m["last"], m["p1"], m["p5"], m["p15"], m["p1h"], m["p4h"], vol_label, sp))

        # Update display order to match what we actually rendered (keeps j/k intuitive)
        self._display_order = [r[0] for r in rows] or list(universe)
        if self.selected_symbol not in self._display_order and self._display_order:
            self.selected_symbol = self._display_order[0]

        title = "Watchlist"
        if self.universe_mode == "AI_BUYS":
            title = f"AI Buys ({len(self.ai_buylist)}/{AI_BUYLIST_SIZE})"
        title += f"  •  view={self.watch_view}"
        self.watch_box.title = title
        self.watch_box.border_style = BORDER_MARKET

        self.watch_box.update_content(self._table_watchlike(rows) if rows else Text("Warming up…", style="dim"))

    def render_discovery_ladder(self):
        # Ladder: not a duplicate table. Shows top anomalies with score bar + badges.
        universe = self._current_universe()
        ranked = []
        for s in universe:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            p5 = m.get("p5") or 0.0
            p15 = m.get("p15") or 0.0
            vz = float(m.get("volz") or 0.0)
            rsi = m.get("rsi")
            score = abs(p15) + abs(p5) * 0.7 + max(0, vz) * 1.3 + (0.6 if (rsi is not None and (rsi >= RSI_OVERBOUGHT or rsi <= RSI_OVERSOLD)) else 0.0)
            ranked.append((score, s, p5, p15, vz, rsi))
        ranked.sort(reverse=True, key=lambda x: x[0])
        top = ranked[:DISCOVERY_ROWS]

        if not top:
            self.discovery_box.update_content(Text("Warming up…", style="dim"))
            return

        max_score = max(1e-6, top[0][0])

        lines: List[Text] = []
        for score, s, p5, p15, vz, rsi in top:
            row = Text()
            row.append(self._marker_for_symbol(s))
            row.append(" ", style="dim")
            row.append(f"{s:<9}", style="magenta")
            row.append(" ", style="dim")

            # Score bar
            bar = mini_bar(clamp(score / max_score, 0.0, 1.0), width=12, color="cyan")
            row.append(bar)

            row.append("  ", style="dim")
            row.append(f"5m {fmt_pct(p5)}", style=color_pct(p5))
            row.append("  ", style="dim")
            row.append(f"15m {fmt_pct(p15)}", style=color_pct(p15))

            if vz >= 2.0:
                vlabel, vstyle = volz_to_label(vz)
                row.append("  ", style="dim")
                row.append(vlabel.replace("VOL:", ""), style=vstyle)

            if rsi is not None and (rsi >= RSI_OVERBOUGHT or rsi <= RSI_OVERSOLD):
                row.append("  ", style="dim")
                row.append(f"RSI {rsi:.0f}", style="yellow")

            lines.append(row)

        tip = Text("\nTip: d cycles watch views • Enter locks focus • f freeze order", style="bright_black")
        self.discovery_box.update_content(Group(*lines, tip))

    def render_new_s30m(self):
        universe = self._current_universe()
        rows = []
        tnow = now()

        for s in universe:
            ser = self.feed.series[s]
            if ser.first_seen and (tnow - ser.first_seen) <= 30 * 60:
                m = self.metrics.get(s)
                if not m:
                    continue
                if m.get("stale"):
                    vol_label = Text("STALE", style="dim")
                    sp = Text("·", style="dim")
                else:
                    vz = float(m.get("volz") or 0.0)
                    vlabel, vstyle = volz_to_label(vz)
                    vol_label = Text(vlabel.replace("VOL:", ""), style=vstyle)
                    sp = self._get_spark(s, 15 * 60, 18)
                rows.append((s, m["last"], m["p1"], m["p5"], m["p15"], m["p1h"], m["p4h"], vol_label, sp))

        rows = rows[:NEW_S30M_ROWS]
        self.new_box.update_content(self._table_watchlike(rows) if rows else Text("No new detections in last 30m.", style="dim"))

    def render_heatmap(self):
        # Phase 1: heatmap downgraded (quieter + smaller) and more “useful”
        universe = self._current_universe()
        scored = []
        for s in universe:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            p15 = m.get("p15")
            if p15 is None:
                continue
            scored.append((abs(p15), s, p15))
        scored.sort(reverse=True, key=lambda x: x[0])
        show = scored[:12]  # smaller

        if not show:
            self.heatmap_box.update_content(Text("Heatmap warming…", style="dim"))
            return

        cols = 3
        cells = []
        for _, s, p15 in show:
            cells.append(Text(f"{s:<8} {fmt_pct(p15):>6}", style=color_pct(p15)))

        lines: List[Text] = []
        for i in range(0, len(cells), cols):
            row = Text()
            for c in cells[i:i + cols]:
                row.append(c)
                row.append("    ", style="dim")
            lines.append(row)

        legend = Text("\nLegend: color = 15m move (top movers only)", style="bright_black")
        self.heatmap_box.update_content(Group(*lines, legend))

    def render_focus(self):
        sym = self.focus_symbol or self._selected_symbol()
        if not sym:
            self.focus_box.update_content(Text("No focus data…", style="dim"))
            return
        m = self.metrics.get(sym)
        if not m:
            self.focus_box.update_content(Text("Warming up…", style="dim"))
            return

        p1 = m.get("p1")
        p5 = m.get("p5")
        p15 = m.get("p15")
        p1h = m.get("p1h")

        rsi = m.get("rsi")
        rsi_val = 0.5 if rsi is None else clamp(rsi / 100.0, 0.0, 1.0)
        mom = clamp(abs(p5 or 0.0) / 2.0, 0.0, 1.0)

        ser = self.feed.series[sym]
        pts = ser.recent_prices(15 * 60, 40)
        diffs = [abs(pts[i] / pts[i - 1] - 1.0) * 100.0 for i in range(1, len(pts)) if pts[i - 1] > 0]
        vol = clamp((statistics.median(diffs) if diffs else 0.0) / 0.25, 0.0, 1.0)

        tgrid = Table.grid(expand=True)
        tgrid.add_column()
        title = f"{sym}   Last {fmt_price(m['last'])}"
        if m.get("stale"):
            title += f"   (STALE {m.get('age', 0):.0f}s)"
        tgrid.add_row(Text(title, style="bold white"))

        pct_line = Text(" ")
        pct_line.append("1m ", style="dim");  pct_line.append(pct_cell(p1))
        pct_line.append("   ", style="dim")
        pct_line.append("5m ", style="dim");  pct_line.append(pct_cell(p5))
        pct_line.append("   ", style="dim")
        pct_line.append("15m ", style="dim"); pct_line.append(pct_cell(p15))
        pct_line.append("   ", style="dim")
        pct_line.append("1h ", style="dim");  pct_line.append(pct_cell(p1h))
        tgrid.add_row(pct_line)
        tgrid.add_row(Text(""))

        line1 = Text("RSI14: ", style="dim")
        if rsi is None:
            line1.append("· ", style="dim")
            line1.append(mini_bar(rsi_val, 18, "cyan"))
        else:
            rsi_style = "yellow" if rsi >= RSI_OVERBOUGHT else ("cyan" if rsi <= RSI_OVERSOLD else "white")
            line1.append(f"{rsi:.1f} ", style=rsi_style)
            line1.append(mini_bar(rsi_val, 18, rsi_style))

        line2 = Text("Momentum: ", style="dim"); line2.append(mini_bar(mom, 18, "green"))
        line3 = Text("Volatility: ", style="dim"); line3.append(mini_bar(vol, 18, "magenta"))

        sp1 = self._get_spark(sym, 60 * 5, 18)
        sp2 = self._get_spark(sym, 60 * 15, 18)
        sp3 = self._get_spark(sym, 60 * 60, 18)

        line4 = Text("Multi-TF  ", style="dim")
        line4.append("5m ", style="dim"); line4.append(sp1 or "·", style="white" if sp1 else "dim")
        line4.append("\n         ", style="dim")
        line4.append("15m ", style="dim"); line4.append(sp2 or "·", style="white" if sp2 else "dim")
        line4.append("\n         ", style="dim")
        line4.append("1h  ", style="dim"); line4.append(sp3 or "·", style="white" if sp3 else "dim")

        rule = Text("\nRule: follow-through confirms; invalidate if price slips back into prior range.", style="bright_black")
        self.focus_box.update_content(Group(tgrid, line1, line2, line3, line4, rule))

    def render_research_bay(self):
        universe = self._current_universe()

        scored = []
        for s in universe:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            scored.append((self.ema_score.get(s, 0.0), s))
        scored.sort(reverse=True)
        top_syms = [s for _, s in scored[:RESEARCH_ROWS]]

        table = Table(show_header=True, header_style="bold bright_white", expand=True, pad_edge=False)
        table.add_column("", no_wrap=True, width=1)
        table.add_column("Sym", no_wrap=True)
        table.add_column("Why", overflow="fold")
        table.add_column("Vol", no_wrap=True)
        table.add_column("Risk", no_wrap=True)
        table.add_column("Trigger", overflow="fold")

        for s in top_syms:
            m = self.metrics.get(s)
            if not m:
                continue

            p15 = m.get("p15")
            p5 = m.get("p5")
            rsi = m.get("rsi")
            vz = float(m.get("volz") or 0.0)

            why = []
            trigger = []

            if vz >= 2.0:
                why.append("VOL UNUSUAL")
                trigger.append("confirm follow-through")

            if (p15 is not None and abs(p15) >= 0.6) or (p5 is not None and abs(p5) >= 0.35):
                why.append("momentum")
                trigger.append("hold; watch retrace")

            if p5 is not None and p15 is not None:
                if (p5 > 0 and p15 > 0) or (p5 < 0 and p15 < 0):
                    why.append("trend aligned")
                else:
                    why.append("chop / reversal")
                    trigger.append("wait for break")

            if rsi is not None:
                if rsi <= 35:
                    why.append("oversold")
                    trigger.append("bounce + RSI revert")
                elif rsi >= 65:
                    why.append("overbought")
                    trigger.append("fade + RSI revert")

            if not why:
                why.append("watch structure")
                trigger.append("no edge yet")

            vlabel, vstyle = volz_to_label(vz)
            vol_txt = Text(vlabel.replace("VOL:", ""), style=vstyle)

            risk_txt = Text("normal", style="dim")
            if rsi is not None and (rsi <= 25 or rsi >= 75):
                risk_txt = Text("RSI extreme", style="yellow")
            if p5 is not None and abs(p5) >= 1.0:
                risk_txt = Text("fast move", style="magenta")

            row_style = self._row_style_for_symbol(s)

            table.add_row(
                self._marker_for_symbol(s),
                s,
                Text(" + ".join(why), style="magenta"),
                vol_txt,
                risk_txt,
                Text("; ".join(trigger)[:80], style="bright_black"),
                style=row_style,
            )

        self.research_box.update_content(table if top_syms else Text("Warming up…", style="dim"))

    def render_pulse(self):
        reg, breadth, vol, risk_on, btc_bias = self._compute_regime()
        if reg == "WARMING":
            self.pulse_box.update_content(Text("Warming up… (need 15m history)", style="dim"))
            return

        pcts = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            v = m.get("p15")
            if v is not None:
                pcts.append(v)

        greens = sum(1 for x in pcts if x > 0)
        reds = sum(1 for x in pcts if x < 0)
        flat = len(pcts) - greens - reds

        l0 = Text("REGIME: ", style="bright_black")
        reg_style = "cyan" if reg == "CHOP" else ("green" if reg == "RISK-ON" else ("red" if reg == "RISK-OFF" else "white"))
        l0.append(reg, style=f"bold {reg_style}")

        l1 = Text("Breadth: ", style="dim")
        l1.append(f"{greens}↑ ", style="green")
        l1.append(f"{reds}↓ ", style="red")
        l1.append(f"{flat}·", style="dim")
        l1.append("   ", style="dim")
        l1.append(mini_bar(breadth, 18, "cyan"))

        l2 = Text("Vol (median |15m|): ", style="dim")
        l2.append(f"{vol:.2f}%", style="magenta")

        l3 = Text("Risk-on (alts avg 15m): ", style="dim")
        l3.append(f"{risk_on:+.2f}%", style=color_pct(risk_on))

        l4 = Text("BTC bias (15m): ", style="dim")
        if btc_bias is None:
            l4.append("·", style="dim")
        else:
            l4.append(f"{btc_bias:+.2f}%", style=color_pct(btc_bias))

        self.pulse_box.update_content(Group(l0, l1, l2, l3, l4))

    def render_wraith(self):
        status = self.wraith_status
        if status.severity == "STRONG":
            self.wraith_box.border_style = BORDER_ALERT
            status_style = "bold red"
        elif status.status == "not_configured":
            self.wraith_box.border_style = BORDER_INFO
            status_style = "dim"
        else:
            self.wraith_box.border_style = BORDER_MARKET
            status_style = "bold cyan"

        line0 = Text("STATUS: ", style="bright_black")
        line0.append(status.status.replace("_", " ").upper(), style=status_style)

        line1 = Text("Gate: ", style="dim")
        if status.ready_for_paper is None:
            line1.append("unknown", style="dim")
        else:
            line1.append(
                "READY" if status.ready_for_paper else "BLOCKED",
                style="green" if status.ready_for_paper else "bold red",
            )
        line1.append(f"  Market: {status.market_status}", style="dim")

        line2 = Text(f"Paper: {status.paper_status}", style="dim")
        if status.operational_gate:
            line2.append(f"  Op gate: {status.operational_gate}", style="cyan")

        lines = [line0, line1, line2]
        if status.regime or status.risk_state:
            line3 = Text("Decision: ", style="dim")
            line3.append(status.regime or "unknown", style="magenta")
            line3.append(f" / {status.risk_state or 'unknown'}", style="yellow")
            if status.target_btc and status.target_eth and status.target_cash:
                line3.append(
                    f"  B/E/C {status.target_btc}/{status.target_eth}/{status.target_cash}",
                    style="bright_black",
                )
            lines.append(line3)

        if status.generated_at:
            lines.append(Text(f"Heartbeat: {status.generated_at}", style="bright_black"))

        for alert in status.alerts[:2]:
            alert_style = "bold red" if alert.severity == "STRONG" else "yellow"
            lines.append(Text(f"{alert.severity} {alert.code}: {alert.title}", style=alert_style))

        lines.append(Text(status.reason[:180], style="white" if status.severity == "STRONG" else "dim"))
        self.wraith_box.update_content(Group(*lines))

    def render_alerts(self):
        if not self.alerts:
            self.alerts_box.update_content(Text("No BUY/SELL signals yet.", style="dim"))
            return

        table = Table(show_header=True, header_style="bold bright_white", expand=True, pad_edge=False)
        table.add_column("Time", no_wrap=True, width=8)
        table.add_column("Side", no_wrap=True, width=6)
        table.add_column("Sym", no_wrap=True, width=9)
        table.add_column("Reason", overflow="ellipsis")

        tnow = now()
        buy60 = sell60 = strong60 = 0
        for a in self.alerts:
            if (tnow - a.ts) <= 60 * 60:
                if a.side == "BUY":
                    buy60 += 1
                else:
                    sell60 += 1
                if a.strength == "STRONG":
                    strong60 += 1

        for a in list(self.alerts)[:ALERT_ROWS]:
            tstr = time.strftime("%H:%M:%S", time.localtime(a.ts))
            side_style = "bold green" if a.side == "BUY" else "bold red"
            strength_style = "bold yellow" if a.strength == "STRONG" else "white"

            row_reason = a.reason
            if a.strength == "STRONG":
                row_reason = f"STRONG — {row_reason}"

            table.add_row(
                tstr,
                Text(a.side, style=side_style),
                Text(a.symbol, style="magenta"),
                Text(row_reason, style=strength_style),
            )

        tip = Text("\n", style="bright_black")
        tip.append(f"last 60m: BUY {buy60} | SELL {sell60} | STRONG {strong60}", style="bright_black")
        tip.append("   •  g strict | a ack", style="bright_black")
        self.alerts_box.update_content(Group(table, tip))

    def render_llm_panels(self):
        # Heartbeat is informational now: quieter
        self.llm_heartbeat_box.update_content(Text(self.last_heartbeat_text or "", style="white"))

        act = self.last_action_text or ""
        t = Text()
        if act.startswith("BUY:"):
            t.append(act, style="bold green")
        elif act.startswith("SELL:"):
            t.append(act, style="bold red")
        elif act.startswith("CAUTION:"):
            t.append(act, style="bold yellow")
        else:
            t.append(act, style="white")
        self.llm_action_box.update_content(t)

    def render_radar(self):
        ranked = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            p5 = m.get("p5")
            rsi = m.get("rsi") or 50.0
            vz = float(m.get("volz") or 0.0)
            score = abs(p5 or 0.0) + max(0, vz) * 1.2 + (0.8 if (rsi >= RSI_OVERBOUGHT or rsi <= RSI_OVERSOLD) else 0.0)
            ranked.append((score, s, p5, vz, rsi))
        ranked.sort(reverse=True, key=lambda x: x[0])
        top = ranked[:RADAR_TOP]

        lines = []
        for _, s, p5, vz, rsi in top:
            why = []
            if p5 is not None and abs(p5) >= 0.5:
                why.append(f"5m {p5:+.2f}%")
            if vz >= 2.0:
                vlabel, _ = volz_to_label(vz)
                why.append(vlabel.replace("VOL:", ""))
            if rsi >= RSI_OVERBOUGHT:
                why.append(f"RSI {rsi:.0f} (hot)")
            elif rsi <= RSI_OVERSOLD:
                why.append(f"RSI {rsi:.0f} (oversold)")

            st = Text("• ", style="dim")
            st.append(f"{s}", style="magenta")
            st.append("  →  ", style="dim")
            st.append(" | ".join(why) if why else "No major anomaly.", style="white")
            lines.append(st)

        tip = Text("\nTip: d view • j/k select • Enter lock • u AI • b refresh • g strict • a ack", style="bright_black")
        self.radar_box.update_content(Group(*lines, tip))

    def render_event_feed(self):
        lines = list(self.events)[:EVENT_ROWS]
        txt = Text()
        for line in reversed(lines):
            if "ALERT[STRONG" in line or "WRAITH[STRONG]" in line:
                txt.append(line + "\n", style="bold red")
            elif "ALERT[INFO" in line or "WRAITH[INFO]" in line:
                txt.append(line + "\n", style="yellow")
            elif "IMPORTANT" in line:
                txt.append(line + "\n", style="bold yellow")
            elif "WARN" in line:
                txt.append(line + "\n", style="yellow")
            else:
                txt.append(line + "\n", style="dim")
        self.event_box.update_content(txt)

    # ==========================
    # LLM prompts
    # ==========================

    async def run_heartbeat_llm(self):
        try:
            snapshot = self.make_market_snapshot()
            prompt = (
                "You are a concise crypto market analyst. Kraken-only.\n"
                "Give ONE regime label, then 3 bullets. Avoid hype.\n\n"
                f"{snapshot}\n\n"
                "Format:\n"
                "REGIME: <few words>\n"
                "- <bullet>\n"
                "- <bullet>\n"
                "- <bullet>\n"
            )
            text = await self.ollama.generate(LLM_HEARTBEAT_MODEL, prompt, temperature=0.35)
            self.last_heartbeat_text = text[:900]
            await self.push_event(f"LLM: heartbeat ok (model={LLM_HEARTBEAT_MODEL})")
        except Exception as e:
            self.last_heartbeat_text = f"OLLAMA ERROR: {type(e).__name__}: {e}"
            await self.push_event(f"WARN: Ollama heartbeat error: {type(e).__name__} {e}")

    async def run_action_llm(self, sig: Dict):
        try:
            snapshot = self.make_market_snapshot(focus=sig["symbol"])
            label = sig["label"]
            prompt = (
                "You are an execution-minded crypto assistant. Kraken-only.\n"
                "Return ONE line only starting with BUY: or SELL: or CAUTION:\n\n"
                f"IMPORTANT SIGNAL:\n"
                f"- symbol={sig['symbol']}\n"
                f"- label_hint={label}\n"
                f"- reason={sig['reason']}\n\n"
                f"{snapshot}\n\n"
                "One-line decision (no extra lines):"
            )
            text = await self.ollama.generate(LLM_ACTION_MODEL, prompt, temperature=0.40)
            text = text.replace("\n", " ").strip()
            if not (text.startswith("BUY:") or text.startswith("SELL:") or text.startswith("CAUTION:")):
                text = f"{label}: {text}"
            self.last_action_text = text[:240]
            await self.push_event(f"IMPORTANT: action updated for {sig['symbol']} ({label})")
        except Exception as e:
            self.last_action_text = f"CAUTION: OLLAMA ERROR: {type(e).__name__}: {str(e)[:120]}"
            await self.push_event(f"WARN: Ollama action error: {type(e).__name__} {e}")

    def make_market_snapshot(self, focus: Optional[str] = None) -> str:
        focus = focus or "BTC/USD"
        movers = []
        for s in WATCHLIST:
            m = self.metrics.get(s)
            if not m or m.get("stale"):
                continue
            p15 = m.get("p15") or 0.0
            p5 = m.get("p5") or 0.0
            vz = float(m.get("volz") or 0.0)
            movers.append((abs(p15) + abs(p5) * 0.7 + max(0, vz) * 1.2, s, p5, p15, vz))
        movers.sort(reverse=True, key=lambda x: x[0])

        lines = []
        lines.append("TOP MOVERS (5m / 15m / volume):")
        for _, s, p5, p15, vz in movers[:6]:
            vlabel, _ = volz_to_label(vz)
            lines.append(f"- {s}: 5m {p5:+.2f}% | 15m {p15:+.2f}% | {vlabel.replace('VOL:', 'VOL ')}")

        m = self.metrics.get(focus)
        if m:
            rsi = m.get("rsi")
            vlabel, _ = volz_to_label(float(m.get("volz") or 0.0))
            lines.append("")
            lines.append(f"FOCUS {focus}: last {fmt_price(m['last'])}")
            l1, l5, l15, l60 = m.get("p1"), m.get("p5"), m.get("p15"), m.get("p1h")
            if None not in (l1, l5, l15, l60):
                lines.append(f"- 1m {l1:+.2f}% | 5m {l5:+.2f}% | 15m {l15:+.2f}% | 1h {l60:+.2f}%")
            else:
                lines.append("- (insufficient history for some TFs)")
            lines.append(f"- {vlabel.replace('VOL:', 'VOL ')} | RSI {rsi:.1f}" if rsi is not None else f"- {vlabel.replace('VOL:', 'VOL ')} | RSI ·")

        return "\n".join(lines)

    # ==========================
    # Huski persona + alert yell
    # ==========================

    def _huski_style_rules(self) -> str:
        return (
            "You are Huski: a foul-mouthed, snarky husky mascot inside a trading terminal.\n"
            "Tone: witty, petty, sarcastic, fast.\n"
            "You MAY swear (comedic, not hateful).\n"
            "You MUST NOT use slurs or hatred toward protected groups.\n"
            "Keep it 1–2 short lines.\n"
            "Avoid repeating the same vibe or joke from the last 3 lines.\n"
        )

    def _huski_seed(self) -> str:
        modes = [
            "roast the market like it owes you money",
            "be a sports commentator for candles",
            "act like a tired engineer debugging WS",
            "deliver a petty one-liner about humans",
            "do a dramatic overreaction in 6 words",
            "be unexpectedly poetic for 3 words then swear",
        ]
        self._huski_mode = (self._huski_mode + 1) % len(modes)
        return modes[self._huski_mode]

    def _huski_context(self) -> str:
        ws_age = (now() - self.feed.last_ws_msg) if self.feed.last_ws_msg else 9999
        ws_fresh = self.feed.ws_ok and ws_age < 10.0
        ws_state = "WS LIVE" if ws_fresh else ("WS STALE" if self.feed.ws_ok else "REST")
        sel = self._selected_symbol() or "—"
        focus = self.focus_symbol or "—"
        sig = self.detect_important_signal()
        sig_line = "none"
        if sig:
            sig_line = f"{sig['symbol']} {sig['label']} ({sig['reason']})"

        last3 = list(self.huski_memory)[-3:]
        mem = "\n".join(last3) if last3 else "(none yet)"

        return (
            f"STATE: {ws_state} (age={ws_age:.1f}s) | uni={self.universe_mode} | sel={sel} | focus={focus} | important={sig_line}\n"
            f"SEED: {self._huski_seed()}\n"
            f"LAST_3_LINES:\n{mem}\n"
        )

    async def run_huski_chatter(self):
        try:
            snapshot = self.make_market_snapshot(focus=self.focus_symbol or self._selected_symbol() or "BTC/USD")
            prompt = (
                self._huski_style_rules()
                + "\n"
                + self._huski_context()
                + "\nMARKET SNAPSHOT:\n"
                + snapshot
                + "\n\nNow say ONE fresh snarky line as Huski:"
            )
            text = await self.ollama.generate(HUSKI_MODEL, prompt, temperature=0.90)
            text = text.replace("\n", " ").strip()
            if len(text) > 210:
                text = text[:207] + "…"
            self.huski_text = text
            self.huski_memory.append(text)
        except Exception as e:
            self.huski_text = f"Huski: *snarls* (llm hiccup: {type(e).__name__})"

    async def huski_yell_alert(self, symbol: str, title: str, detail: str):
        try:
            prompt = (
                "You are Huski, a snarky husky mascot in a trading terminal.\n"
                "You ONLY speak in a short 1–2 line SHOUT to get attention.\n"
                "Be intense and urgent, but no financial guarantees.\n"
                "No slurs.\n\n"
                f"STRONG ALERT:\n"
                f"- symbol={symbol}\n"
                f"- title={title}\n"
                f"- detail={detail}\n\n"
                "Yell:"
            )
            text = await self.ollama.generate(HUSKI_MODEL, prompt, temperature=0.95)
            text = text.replace("\n", " ").strip()
            if len(text) > 220:
                text = text[:217] + "…"
            self.huski_text = text
            self.huski_memory.append(text)
            await self.push_event(f"SYSTEM: Huski yelled STRONG alert for {symbol}")
        except Exception:
            pass

    # ==========================
    # AI Buys universe
    # ==========================

    async def _refresh_ai_buylist(self):
        t = now()
        if (t - self._last_ai_buy_refresh) < AI_BUYLIST_MIN_REFRESH_SEC:
            self.push_event_sync("SYSTEM: AI buys refresh throttled (wait a bit).")
            return

        self._last_ai_buy_refresh = t
        self.push_event_sync("SYSTEM: Generating AI buylist…")

        allowed = list(WATCHLIST)
        snapshot = self.make_market_snapshot(focus=self._selected_symbol() or "BTC/USD")

        prompt = (
            "You are a cautious crypto analyst.\n"
            "Pick a short list of 'strong buy / strong watch' candidates from the ALLOWED list only.\n"
            "You MUST ONLY output symbols in the exact format like BTC/USD from ALLOWED.\n"
            "Return TWO lines:\n"
            "LINE1: comma-separated symbols (max 10)\n"
            "LINE2: one short reason sentence (no hype)\n\n"
            f"ALLOWED:\n{', '.join(allowed)}\n\n"
            f"SNAPSHOT:\n{snapshot}\n"
        )

        try:
            out = await self.ollama.generate(AI_BUYLIST_MODEL, prompt, temperature=0.35)
            lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
            sym_line = lines[0] if lines else ""
            reason = lines[1] if len(lines) > 1 else "AI generated list based on current snapshot."
            picks = parse_symbols_from_text(sym_line, allowed)[:AI_BUYLIST_SIZE]

            if not picks:
                ranked = sorted(allowed, key=lambda s: self.ema_score.get(s, 0.0), reverse=True)
                picks = ranked[:AI_BUYLIST_SIZE]
                reason = "AI output parse failed; using top EMA-score movers as fallback."

            self.ai_buylist = picks
            self.ai_buylist_reason = reason[:140]

            self.push_event_sync(f"SYSTEM: AI buys updated → {', '.join(self.ai_buylist)}")

            if self.universe_mode == "AI_BUYS":
                self._display_order = list(self.ai_buylist)
                if self.selected_symbol not in self._display_order and self._display_order:
                    self.selected_symbol = self._display_order[0]

        except Exception as e:
            self.ai_buylist_reason = f"AI error: {type(e).__name__}"
            self.push_event_sync(f"WARN: AI buys failed: {type(e).__name__} {e}")


def main() -> None:
    """Run WATCHTOWER using settings from the current environment."""

    WatchtowerApp().run()


if __name__ == "__main__":
    main()
