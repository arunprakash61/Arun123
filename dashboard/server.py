# =============================================================================
#  dashboard/server.py  —  Flask + SocketIO real-time dashboard
# =============================================================================
from flask import Flask, render_template, request, jsonify
from flask_socketio import SocketIO, emit
from loguru import logger

app     = Flask(__name__)
app.config["SECRET_KEY"] = "banknifty_algo_secret"
socketio= SocketIO(app, cors_allowed_origins="*", async_mode="eventlet")

# These are set by main.py after creating the engine objects
_trade_mgr  = None
_signal_eng = None
_oi_eng     = None
_angel      = None
_state      = {}   # shared live state dict updated by algo thread

def init(trade_manager, signal_engine, oi_engine, angel_client, state):
    global _trade_mgr, _signal_eng, _oi_eng, _angel, _state
    _trade_mgr  = trade_manager
    _signal_eng = signal_engine
    _oi_eng     = oi_engine
    _angel      = angel_client
    _state      = state

# -------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")

# -------------------------------------------------------------------------
@socketio.on("connect")
def on_connect():
    logger.debug("Dashboard client connected")
    emit("state_update", _state)

@socketio.on("set_mode")
def on_set_mode(data):
    mode = data.get("mode", "paper")
    if _trade_mgr:
        _trade_mgr.set_mode(mode)
        _state["mode"] = mode
        broadcast_state()

@socketio.on("set_lots")
def on_set_lots(data):
    lots = int(data.get("lots", 1))
    if _trade_mgr:
        margin = _trade_mgr.set_lots(lots)
        _state["lots"]            = lots
        _state["margin_required"] = margin
        broadcast_state()

@socketio.on("set_auto_trade")
def on_set_auto(data):
    enabled = bool(data.get("enabled", True))
    if _trade_mgr:
        _trade_mgr.set_auto_trade(enabled)
        _state["auto_trade"] = enabled
        broadcast_state()

@socketio.on("force_trade")
def on_force_trade(data):
    direction = data.get("direction", "BUY")
    ltp       = _state.get("bn_ltp", 0)
    if _trade_mgr and ltp:
        _trade_mgr.enter_trade(direction, ltp)
        broadcast_state()

@socketio.on("close_all")
def on_close_all():
    if _trade_mgr:
        _trade_mgr.close_all("manual close from dashboard")
        broadcast_state()

@socketio.on("update_notify")
def on_notify(data):
    import config
    key = data.get("key")
    val = bool(data.get("value", True))
    notify_map = {
        "entry":    "NOTIFY_ENTRY",
        "exit":     "NOTIFY_EXIT",
        "near_sig": "NOTIFY_NEAR_SIG",
        "summary":  "NOTIFY_SUMMARY",
        "drawdown": "NOTIFY_DRAWDOWN",
        "session":  "NOTIFY_SESSION",
    }
    if key in notify_map:
        setattr(config, notify_map[key], val)
        _state.setdefault("notify", {})[key] = val
        broadcast_state()

# -------------------------------------------------------------------------
def broadcast_state():
    socketio.emit("state_update", _state)

def push_log(msg, level="info"):
    """Push a log entry to dashboard activity log."""
    import datetime
    entry = {
        "time":  datetime.datetime.now().strftime("%H:%M"),
        "msg":   msg,
        "level": level
    }
    _state.setdefault("log", []).insert(0, entry)
    _state["log"] = _state["log"][:50]   # keep last 50 lines
    socketio.emit("log_update", entry)

def run():
    import config
    logger.info(f"Dashboard running at http://{config.DASHBOARD_HOST}:{config.DASHBOARD_PORT}")
    socketio.run(app, host=config.DASHBOARD_HOST, port=config.DASHBOARD_PORT, debug=False)
