# =============================================================
#  state.py  —  Thread-safe shared state across all modules
# =============================================================
import threading
from datetime import datetime
import config

_lock = threading.Lock()

state = {
    # --- Mode ---
    "mode": config.MODE,                 # "paper" or "live"

    # --- Live price ---
    "ltp": 0.0,
    "prev_close": 0.0,
    "change_pts": 0.0,
    "change_pct": 0.0,

    # --- Session ---
    "session_phase": "Pre-market",       # Pre-market / Open Range / Window 1 / Lunch / Window 2 / Close
    "market_open": False,

    # --- Opening range (formed 9:15–9:45) ---
    "or_high": 0.0,
    "or_low":  0.0,
    "or_set":  False,

    # --- Key levels ---
    "pdh":       0.0,   # Previous day high
    "pdl":       0.0,   # Previous day low
    "vwap":      0.0,
    "max_pain":  0.0,
    "cpr_width": 0.0,

    # --- Pre-market checklist ---
    "premarket": {
        "gift_nifty":  "---",
        "us10y_yield": "---",
        "dxy":         "---",
        "crude":       "---",
        "fii_futures": "---",
        "cpr_width":   "---",
    },

    # --- Constituents ---
    "constituents": {
        "HDFC Bank":  {"chg": 0.0, "bias": "neu"},
        "ICICI Bank": {"chg": 0.0, "bias": "neu"},
        "Kotak Bank": {"chg": 0.0, "bias": "neu"},
        "Axis Bank":  {"chg": 0.0, "bias": "neu"},
        "SBI":        {"chg": 0.0, "bias": "neu"},
    },

    # --- PCR & OI ---
    "pcr":           0.0,
    "pcr_trend":     "flat",   # "rising" / "falling" / "flat"
    "pcr_prev":      0.0,
    "put_oi":        0,
    "call_oi":       0,
    "oi_last_update": None,

    # --- Signal scoring ---
    "score":         0,
    "direction":     "NONE",   # "BUY" / "SELL" / "NONE"
    "score_detail": {
        "structure": {"score": 0, "max": 4, "checks": []},
        "options":   {"score": 0, "max": 4, "checks": []},
        "global":    {"score": 0, "max": 2, "checks": []},
    },
    "trigger_ok":    False,
    "skip_reason":   "Initialising...",

    # --- M15 candles for chart (last 20) ---
    "candles": [],   # list of {t, o, h, l, c, v}

    # --- Active trade ---
    "trade": None,   # dict when trade open, None when flat
    # trade = {
    #   direction, entry, sl, target, lots, entry_time,
    #   trail_sl, be_moved, open_pnl, token, order_id (live only)
    # }

    # --- P&L tracking ---
    "day_realised":   0.0,
    "day_open":       0.0,    # floating P&L of open trade
    "day_total":      0.0,    # realised + open
    "day_open_eq":    0.0,    # equity at start of day (for DD calc)
    "week_open_eq":   0.0,
    "day_dd_pct":     0.0,
    "week_dd_pct":    0.0,
    "trades_today":   0,
    "wins_today":     0,
    "losses_today":   0,
    "daily_halted":   False,
    "weekly_halted":  False,
    "closed_trades":  [],     # list of completed trade dicts

    # --- Activity log (last 30 entries) ---
    "log": [],

    # --- BankNifty futures token (fetched at startup) ---
    "bn_token":    None,
    "bn_symbol":   None,
    "bn_expiry":   None,

    # --- Chart thread status ---
    "chart_last_update": None,
    "algo_last_scan":    None,
}

def get(key):
    with _lock:
        return state.get(key)

def set(key, value):
    with _lock:
        state[key] = value

def update(d):
    with _lock:
        state.update(d)

def get_all():
    with _lock:
        import copy
        return copy.deepcopy(state)

def add_log(msg, level="info"):
    """Add entry to activity log (keeps last 50)."""
    with _lock:
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "msg":  msg,
            "level": level   # "info" / "success" / "warn" / "error"
        }
        state["log"].insert(0, entry)
        state["log"] = state["log"][:50]
