# =============================================================================
#  main.py  —  BankNifty Algo entry point
#  Usage: python3 main.py
#  Then open: http://127.0.0.1:5000
# =============================================================================
import threading, time, sys
from datetime import datetime
from loguru import logger

import config
from algo.angel_client  import AngelClient
from algo.oi_engine     import OIEngine
from algo.signal_engine import SignalEngine
from algo.trade_manager import TradeManager
from algo.notifier      import Notifier
from dashboard          import server as dash

# ── Shared live state dict (broadcast to dashboard) ─────────────────────────
state = {
    "mode":           "paper",
    "lots":           config.DEFAULT_LOTS,
    "auto_trade":     True,
    "bn_ltp":         0,
    "bn_chg":         0,
    "bn_chg_pct":     0,
    "hdfcbank_pct":   0,
    "icicibank_pct":  0,
    "session":        "pre_market",
    "signal":         "NONE",
    "signal_reason":  "Initialising...",
    "struct_score":   0,
    "options_score":  0,
    "global_score":   0,
    "total_score":    0,
    "conditions":     {},
    "candles":        [],
    "or_high":        0,
    "or_low":         0,
    "vwap":           0,
    "pcr":            1.0,
    "put_oi":         0,
    "call_oi":        0,
    "put_oi_change":  0,
    "call_oi_change": 0,
    "max_pain":       0,
    "pdh": 0,"pdl": 0,"pdc": 0,
    "cpr_top":0,"cpr_bot":0,"cpr_width":0,
    "gift_nifty_chg": 0,"us10y_chg": 0,"dxy_chg": 0,"crude_chg": 0,
    "fii_net":        "UNKNOWN",
    "day_pnl":        0,"day_realised":0,"day_unrealised":0,
    "wins": 0,"losses": 0,"trades_count":0,"max_trades":config.MAX_TRADES_PER_DAY,
    "position":       None,
    "margin_required":0,
    "log":            [],
    "auto_trade":     True,
}

# ── Globals ──────────────────────────────────────────────────────────────────
angel    = AngelClient()
notifier = Notifier()
oi_eng   = OIEngine(angel)
sig_eng  = SignalEngine(oi_eng)
trade_mgr= TradeManager(angel, notifier)

_prev_day     = datetime.now().date()
_bn_open      = 0
_candles_cache= []
_last_candle_ts = None

# ── Helpers ──────────────────────────────────────────────────────────────────
def log(msg, level="info"):
    getattr(logger, level)(msg)
    dash.push_log(msg, level)

def fmt_inr(n): return f"₹{n:+,.0f}"

# ── Algo main loop (every ~5 seconds) ────────────────────────────────────────
def algo_loop():
    global _prev_day, _bn_open, _candles_cache, _last_candle_ts

    logger.info("Algo loop started")
    while True:
        try:
            now  = datetime.now()
            today= now.date()

            # Day rollover
            if today != _prev_day:
                _prev_day = today
                trade_mgr.reset_day()
                _bn_open = 0
                _candles_cache = []
                log("New trading day — counters reset", "info")

            # Fetch live prices
            bn_ltp    = angel.get_banknifty_ltp()    or state["bn_ltp"]
            hdfc_ltp  = angel.get_hdfcbank_ltp()     or 0
            icici_ltp = angel.get_icicibank_ltp()    or 0

            # Opening price for % change
            if _bn_open == 0 and bn_ltp > 0:
                _bn_open = bn_ltp

            bn_chg     = bn_ltp - _bn_open if _bn_open else 0
            bn_chg_pct = (bn_chg / _bn_open * 100) if _bn_open else 0

            # Constituent % change (approximate using current LTP vs PDC)
            hdfc_pct  = ((hdfc_ltp  - 1700) / 1700 * 100) if hdfc_ltp  else 0   # rough ref price
            icici_pct = ((icici_ltp - 1200) / 1200 * 100) if icici_ltp else 0

            # Update trade P&L
            trade_mgr.update_position(bn_ltp)

            # Signal evaluation on each new 15min candle
            session = sig_eng.get_session()
            if session in ("window1", "window2", "opening_range"):
                # Update VWAP and OR using cached candles
                today_candles = [c for c in _candles_cache
                                 if c[0][:10] == str(today)]
                sig_eng.update_vwap(today_candles)

                if session == "opening_range" and len(today_candles) >= 2:
                    sig_eng.set_opening_range(today_candles)

                # Only evaluate on new candle close
                if today_candles:
                    last_ts = today_candles[-1][0]
                    if last_ts != _last_candle_ts:
                        _last_candle_ts = last_ts
                        signal = sig_eng.evaluate(today_candles, hdfc_pct, icici_pct)

                        # Near signal alert
                        if sig_eng.total_score >= 6 and signal == "NONE":
                            notifier.near_signal(sig_eng.total_score,
                                "BULL" if sig_eng.struct_score >= 2 else "BEAR")

                        # Auto trade
                        if signal in ("BUY","SELL") and trade_mgr.auto_trade:
                            if sig_eng.can_trade():
                                entered = trade_mgr.enter_trade(signal, bn_ltp)
                                if entered:
                                    log(f"AUTO {signal} @ {bn_ltp:.0f} | Score {sig_eng.total_score}/10", "green")

            # Force close at session end
            if session == "closed" and trade_mgr.has_open_position():
                trade_mgr.close_all("session end 15:00")
                log("Session ended — all positions closed", "yellow")
                notifier.daily_summary(trade_mgr)

            # Build state snapshot
            tm_state = trade_mgr.to_dict()
            si_state = sig_eng.to_dict()
            oi_state = oi_eng.to_dict()

            state.update({
                "bn_ltp":         bn_ltp,
                "bn_chg":         round(bn_chg, 2),
                "bn_chg_pct":     round(bn_chg_pct, 2),
                "hdfcbank_pct":   round(hdfc_pct, 2),
                "icicibank_pct":  round(icici_pct, 2),
                "session":        session,
                "candles":        _candles_cache[-60:],   # last 60 bars for chart
                **si_state,
                **oi_state,
                **{k:v for k,v in tm_state.items() if k not in ("trades_today",)},
            })
            dash.broadcast_state()

        except Exception as e:
            logger.error(f"Algo loop error: {e}")

        time.sleep(5)

# ── Chart data thread (every 15 seconds) ────────────────────────────────────
def chart_thread():
    global _candles_cache
    logger.info("Chart thread started")
    while True:
        try:
            candles = angel.get_candles()
            if candles:
                _candles_cache = candles
                oi_eng.refresh_prev_day(candles)
        except Exception as e:
            logger.error(f"Chart thread error: {e}")
        time.sleep(config.CHART_REFRESH)

# ── OI thread (every 3 minutes) ─────────────────────────────────────────────
def oi_thread():
    logger.info("OI thread started")
    while True:
        try:
            oi_eng.refresh_oi()
        except Exception as e:
            logger.error(f"OI thread error: {e}")
        time.sleep(config.OI_REFRESH)

# ── Global cues thread (every 5 minutes) ────────────────────────────────────
def global_thread():
    logger.info("Global cues thread started")
    while True:
        try:
            oi_eng.refresh_global()
        except Exception as e:
            logger.error(f"Global thread error: {e}")
        time.sleep(config.GLOBAL_REFRESH)

# ── Startup ──────────────────────────────────────────────────────────────────
def main():
    logger.info("=" * 60)
    logger.info("  BankNifty Algo — starting up")
    logger.info("=" * 60)

    # Connect to Angel SmartAPI
    if config.ANGEL_CLIENT_ID == "YOUR_CLIENT_ID":
        logger.warning("Angel credentials not set in config.py — running in DEMO mode")
        logger.warning("Dashboard will show sample data. Edit config.py to connect live.")
    else:
        if not angel.connect():
            logger.error("Angel connection failed. Check credentials in config.py")
            sys.exit(1)
        log("Angel SmartAPI connected", "green")
        trade_mgr.set_lots(config.DEFAULT_LOTS)

    # Init dashboard
    dash.init(trade_mgr, sig_eng, oi_eng, angel, state)

    # Start background threads (daemon = auto-stop when main exits)
    threads = [
        threading.Thread(target=chart_thread,  daemon=True, name="ChartThread"),
        threading.Thread(target=oi_thread,     daemon=True, name="OIThread"),
        threading.Thread(target=global_thread, daemon=True, name="GlobalThread"),
        threading.Thread(target=algo_loop,     daemon=True, name="AlgoLoop"),
    ]
    for t in threads:
        t.start()
        logger.info(f"Started: {t.name}")

    # Run dashboard (blocking)
    logger.info(f"Open browser: http://{config.DASHBOARD_HOST}:{config.DASHBOARD_PORT}")
    dash.run()

if __name__ == "__main__":
    main()
