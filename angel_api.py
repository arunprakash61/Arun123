# =============================================================
#  angel_api.py  —  Angel SmartAPI wrapper
# =============================================================
import time
import json
import threading
import requests
import pyotp
import pandas as pd
from datetime import datetime, timedelta
import pytz

import config
import state

IST = pytz.timezone("Asia/Kolkata")

try:
    from SmartApi import SmartConnect
    from SmartApi.smartWebSocketV2 import SmartWebSocketV2
    ANGEL_AVAILABLE = True
except ImportError:
    ANGEL_AVAILABLE = False
    state.add_log("smartapi-python not installed — run: pip install smartapi-python", "error")

smart_api   = None
ws          = None
auth_token  = None
feed_token  = None
_ws_thread  = None

# ---------------------------------------------------------------
# Instrument master cache
# ---------------------------------------------------------------
_instruments = None

def _load_instruments():
    global _instruments
    if _instruments is not None:
        return _instruments
    url = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
    try:
        resp = requests.get(url, timeout=15)
        _instruments = pd.DataFrame(resp.json())
        state.add_log("Instrument master loaded")
    except Exception as e:
        state.add_log(f"Instrument load failed: {e}", "error")
        _instruments = pd.DataFrame()
    return _instruments

def find_banknifty_futures_token():
    """Find near-expiry BankNifty futures token from Angel instrument master."""
    df = _load_instruments()
    if df.empty:
        return None, None, None

    bn = df[
        (df["name"] == "BANKNIFTY") &
        (df["instrumenttype"] == "FUTIDX") &
        (df["exch_seg"] == "NFO")
    ].copy()

    if bn.empty:
        state.add_log("BankNifty futures not found in instrument master", "error")
        return None, None, None

    today = datetime.now(IST).date()
    bn["expiry_dt"] = pd.to_datetime(bn["expiry"], format="%d%b%Y", errors="coerce").dt.date
    bn = bn[bn["expiry_dt"] >= today].sort_values("expiry_dt")

    if bn.empty:
        state.add_log("No valid BankNifty expiry found", "error")
        return None, None, None

    row = bn.iloc[0]
    token  = str(row["token"])
    symbol = str(row["symbol"])
    expiry = str(row["expiry_dt"])

    state.add_log(f"BankNifty futures: {symbol} | Token: {token} | Expiry: {expiry}", "success")
    state.update({"bn_token": token, "bn_symbol": symbol, "bn_expiry": expiry})
    return token, symbol, expiry

def find_constituent_tokens():
    """Return token map for top BankNifty constituents."""
    df = _load_instruments()
    if df.empty:
        return {}
    syms = {
        "HDFC Bank":  config.HDFC_SYMBOL,
        "ICICI Bank": config.ICICI_SYMBOL,
        "Kotak Bank": config.KOTAK_SYMBOL,
        "Axis Bank":  config.AXIS_SYMBOL,
        "SBI":        config.SBI_SYMBOL,
    }
    tokens = {}
    nse = df[df["exch_seg"] == "NSE"]
    for name, sym in syms.items():
        row = nse[nse["symbol"] == sym]
        if not row.empty:
            tokens[name] = {"token": str(row.iloc[0]["token"]), "symbol": sym}
    return tokens

# ---------------------------------------------------------------
# Login
# ---------------------------------------------------------------
def login():
    global smart_api, auth_token, feed_token
    if not ANGEL_AVAILABLE:
        state.add_log("Angel API not available", "error")
        return False
    try:
        smart_api = SmartConnect(api_key=config.ANGEL_API_KEY)
        totp_val  = pyotp.TOTP(config.ANGEL_TOTP_SECRET).now()
        data      = smart_api.generateSession(
            config.ANGEL_CLIENT_ID,
            config.ANGEL_PASSWORD,
            totp_val
        )
        auth_token = data["data"]["jwtToken"]
        feed_token = smart_api.getfeedToken()
        state.add_log(f"Angel API login success — {config.ANGEL_CLIENT_ID}", "success")
        return True
    except Exception as e:
        state.add_log(f"Login failed: {e}", "error")
        return False

# ---------------------------------------------------------------
# Historical M15 candles
# ---------------------------------------------------------------
def get_m15_candles(token, count=25):
    """Fetch last `count` M15 candles for BankNifty futures."""
    if smart_api is None:
        return []
    try:
        now    = datetime.now(IST)
        start  = now - timedelta(hours=count // 4 + 2)
        params = {
            "exchange":    "NFO",
            "symboltoken": token,
            "interval":    "FIFTEEN_MINUTE",
            "fromdate":    start.strftime("%Y-%m-%d %H:%M"),
            "todate":      now.strftime("%Y-%m-%d %H:%M"),
        }
        resp = smart_api.getCandleData(params)
        if resp and resp.get("data"):
            candles = []
            for c in resp["data"][-count:]:
                candles.append({
                    "t": c[0],
                    "o": float(c[1]),
                    "h": float(c[2]),
                    "l": float(c[3]),
                    "c": float(c[4]),
                    "v": int(c[5]),
                })
            return candles
    except Exception as e:
        state.add_log(f"Candle fetch error: {e}", "warn")
    return []

# ---------------------------------------------------------------
# LTP fetch (REST fallback when WebSocket not connected)
# ---------------------------------------------------------------
def get_ltp(exchange, token, symbol):
    if smart_api is None:
        return 0.0
    try:
        resp = smart_api.ltpData(exchange, symbol, token)
        if resp and resp.get("data"):
            return float(resp["data"]["ltp"])
    except Exception as e:
        state.add_log(f"LTP fetch error: {e}", "warn")
    return 0.0

# ---------------------------------------------------------------
# Option chain — for PCR and Max Pain
# ---------------------------------------------------------------
def get_option_chain(atm_strike):
    """Fetch BankNifty option OI for ATM ± N strikes."""
    if smart_api is None:
        return {}
    df = _load_instruments()
    if df.empty:
        return {}

    today  = datetime.now(IST).date()
    opts   = df[
        (df["name"] == "BANKNIFTY") &
        (df["instrumenttype"].isin(["OPTIDX"])) &
        (df["exch_seg"] == "NFO")
    ].copy()
    opts["expiry_dt"] = pd.to_datetime(opts["expiry"], format="%d%b%Y", errors="coerce").dt.date
    near   = opts[opts["expiry_dt"] >= today].sort_values("expiry_dt")
    if near.empty:
        return {}
    exp    = near["expiry_dt"].iloc[0]
    near   = near[near["expiry_dt"] == exp]

    strikes = [atm_strike + i * config.STRIKE_GAP
               for i in range(-config.OI_STRIKES, config.OI_STRIKES + 1)]

    chain = {}
    for strike in strikes:
        for opt_type in ["CE", "PE"]:
            row = near[
                (near["strike"].astype(float) == float(strike)) &
                (near["symbol"].str.endswith(opt_type))
            ]
            if not row.empty:
                token = str(row.iloc[0]["token"])
                try:
                    resp = smart_api.ltpData("NFO", row.iloc[0]["symbol"], token)
                    if resp and resp.get("data"):
                        d = resp["data"]
                        if strike not in chain:
                            chain[strike] = {}
                        chain[strike][opt_type] = {
                            "oi":  d.get("opentInterest", 0),
                            "ltp": d.get("ltp", 0),
                        }
                except Exception:
                    pass
                time.sleep(0.05)   # avoid rate limit
    return chain

# ---------------------------------------------------------------
# Order placement (live mode only)
# ---------------------------------------------------------------
def place_order(symbol, token, direction, lots, sl, tp):
    """Place BankNifty futures market order. Returns order_id or None."""
    if smart_api is None:
        return None
    try:
        order_type = "BUY" if direction == "BUY" else "SELL"
        qty        = lots * config.LOT_SIZE
        params = {
            "variety":          "NORMAL",
            "tradingsymbol":    symbol,
            "symboltoken":      token,
            "transactiontype":  order_type,
            "exchange":         "NFO",
            "ordertype":        "MARKET",
            "producttype":      "CARRYFORWARD",
            "duration":         "DAY",
            "quantity":         str(qty),
            "stoploss":         "0",
            "squareoff":        "0",
        }
        resp = smart_api.placeOrder(params)
        order_id = resp.get("data", {}).get("orderid")
        state.add_log(f"Order placed: {order_type} {qty} lots | ID: {order_id}", "success")
        return order_id
    except Exception as e:
        state.add_log(f"Order placement failed: {e}", "error")
        return None

def close_order(symbol, token, direction, lots):
    """Close existing position — opposite direction."""
    close_dir = "SELL" if direction == "BUY" else "BUY"
    return place_order(symbol, token, close_dir, lots, 0, 0)

# ---------------------------------------------------------------
# WebSocket — real-time price feed
# ---------------------------------------------------------------
_ws_callbacks = []

def add_price_callback(fn):
    _ws_callbacks.append(fn)

def _on_data(wsapp, msg):
    try:
        data = json.loads(msg) if isinstance(msg, str) else msg
        if data.get("type") == "sf" and data.get("token"):
            ltp = float(data.get("ltp", 0)) / 100.0
            if ltp > 0:
                state.set("ltp", ltp)
                for cb in _ws_callbacks:
                    try:
                        cb(ltp)
                    except Exception:
                        pass
    except Exception:
        pass

def _on_open(wsapp):
    state.add_log("WebSocket connected", "success")

def _on_error(wsapp, err):
    state.add_log(f"WebSocket error: {err}", "warn")

def _on_close(wsapp, code, msg):
    state.add_log("WebSocket closed — will retry in 5s", "warn")
    time.sleep(5)
    start_websocket()

def start_websocket():
    global ws, _ws_thread
    if not ANGEL_AVAILABLE or feed_token is None:
        return
    token = state.get("bn_token")
    if not token:
        return
    try:
        ws = SmartWebSocketV2(
            auth_token,
            config.ANGEL_API_KEY,
            config.ANGEL_CLIENT_ID,
            feed_token
        )
        ws.on_open  = _on_open
        ws.on_data  = _on_data
        ws.on_error = _on_error
        ws.on_close = _on_close

        subscribe_list = [{"exchangeType": 2, "tokens": [token]}]
        _ws_thread = threading.Thread(
            target=ws.connect,
            args=(subscribe_list,),
            daemon=True
        )
        _ws_thread.start()
        state.add_log("WebSocket thread started", "success")
    except Exception as e:
        state.add_log(f"WebSocket start failed: {e}", "error")
