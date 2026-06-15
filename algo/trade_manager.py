# =============================================================================
#  algo/trade_manager.py  —  Trade execution, paper trading, P&L tracking
# =============================================================================
from datetime import datetime
from loguru import logger
import config

class TradeManager:
    def __init__(self, angel_client, notifier):
        self.api       = angel_client
        self.notifier  = notifier
        self.mode      = "paper"    # "paper" or "live"
        self.lots      = config.DEFAULT_LOTS
        self.auto_trade= True

        # Active trade state
        self.position       = None   # dict or None
        self.trades_today   = []     # list of completed trades
        self.trades_count   = 0
        self.day_pnl        = 0.0
        self.day_realised   = 0.0
        self.day_unrealised = 0.0

        # Drawdown tracking
        self.equity_at_open = config.CAPITAL
        self.day_open_pnl   = 0.0

        # Margin cache
        self.margin_required = 0.0

    # -------------------------------------------------------------------------
    def set_mode(self, mode):
        self.mode = mode
        logger.info(f"Trading mode set to: {mode.upper()}")

    def set_lots(self, lots):
        self.lots = max(1, int(lots))
        self.margin_required = self.api.get_margin(self.lots)
        logger.info(f"Lots set to {self.lots} | Margin required: ₹{self.margin_required:,.0f}")
        return self.margin_required

    def set_auto_trade(self, enabled):
        self.auto_trade = enabled

    # -------------------------------------------------------------------------
    def has_open_position(self):
        return self.position is not None

    def can_take_trade(self):
        if self.trades_count >= config.MAX_TRADES_PER_DAY:
            return False, f"Max {config.MAX_TRADES_PER_DAY} trades/day reached"
        if self.has_open_position():
            return False, "Position already open"
        return True, "OK"

    # -------------------------------------------------------------------------
    def enter_trade(self, direction, bn_ltp):
        """Open a new trade — paper or live."""
        can, reason = self.can_take_trade()
        if not can:
            logger.info(f"Trade blocked: {reason}")
            return False

        sl    = bn_ltp - config.SL_POINTS    if direction == "BUY" else bn_ltp + config.SL_POINTS
        tp    = bn_ltp + config.TARGET_POINTS if direction == "BUY" else bn_ltp - config.TARGET_POINTS

        if self.mode == "live":
            order_id = self.api.place_order(direction, self.lots, sl, tp)
            if not order_id:
                logger.error("Live order failed")
                return False
        else:
            order_id = f"PAPER-{datetime.now().strftime('%H%M%S')}"

        self.position = {
            "direction":  direction,
            "lots":       self.lots,
            "entry":      bn_ltp,
            "sl":         sl,
            "tp":         tp,
            "trail_sl":   None,
            "order_id":   order_id,
            "entry_time": datetime.now().strftime("%H:%M:%S"),
            "mode":       self.mode,
            "pnl":        0.0,
            "trail_active": False
        }
        self.trades_count += 1

        msg = (f"{'🟢' if direction=='BUY' else '🔴'} {direction} BANKNIFTY @ {bn_ltp:.0f}\n"
               f"SL: {sl:.0f} · TP: {tp:.0f}\n"
               f"Lots: {self.lots} · Mode: {self.mode.upper()}\n"
               f"Risk: ₹{config.SL_POINTS * self.lots * config.BANKNIFTY_LOT_SIZE:,.0f}")
        self.notifier.send(msg, config.NOTIFY_ENTRY)
        logger.info(f"Trade entered: {direction} @ {bn_ltp} | {self.mode} | {self.lots} lots")
        return True

    # -------------------------------------------------------------------------
    def update_position(self, bn_ltp):
        """Update P&L and manage trailing stop. Called every tick."""
        if not self.position:
            self.day_unrealised = 0
            return

        pos = self.position
        mult = 1 if pos["direction"] == "BUY" else -1
        pts  = (bn_ltp - pos["entry"]) * mult
        pnl  = pts * pos["lots"] * config.BANKNIFTY_LOT_SIZE / 75  # approx ₹ value
        # More accurate: ₹ P&L = points * lots * lot_size (lot_size = 15 units, each pt = ₹1 per unit)
        pnl_inr = pts * pos["lots"] * config.BANKNIFTY_LOT_SIZE
        pos["pnl"] = pnl_inr
        self.day_unrealised = pnl_inr
        self.day_pnl = self.day_realised + self.day_unrealised

        # --- Trailing stop ---
        if pts >= config.TRAIL_ACTIVATE_PTS and not pos["trail_active"]:
            pos["trail_active"] = True
            if pos["direction"] == "BUY":
                pos["trail_sl"] = pos["entry"]    # Move to breakeven first
            else:
                pos["trail_sl"] = pos["entry"]
            logger.info(f"Trail activated — SL moved to breakeven {pos['trail_sl']:.0f}")

        if pos["trail_active"]:
            if pos["direction"] == "BUY":
                new_trail = bn_ltp - config.TRAIL_DISTANCE_PTS
                if pos["trail_sl"] is None or new_trail > pos["trail_sl"]:
                    pos["trail_sl"] = new_trail
                    if self.mode == "live":
                        pass  # TODO: modify order SL via Angel API
            else:
                new_trail = bn_ltp + config.TRAIL_DISTANCE_PTS
                if pos["trail_sl"] is None or new_trail < pos["trail_sl"]:
                    pos["trail_sl"] = new_trail

        # --- Check exits ---
        active_sl = pos["trail_sl"] if pos["trail_active"] and pos["trail_sl"] else pos["sl"]

        if pos["direction"] == "BUY":
            if bn_ltp <= active_sl:
                self._close("SL hit", bn_ltp)
            elif bn_ltp >= pos["tp"]:
                self._close("Target hit", bn_ltp)
        else:
            if bn_ltp >= active_sl:
                self._close("SL hit", bn_ltp)
            elif bn_ltp <= pos["tp"]:
                self._close("Target hit", bn_ltp)

    # -------------------------------------------------------------------------
    def _close(self, reason, bn_ltp):
        if not self.position:
            return
        pos = self.position
        pts = (bn_ltp - pos["entry"]) * (1 if pos["direction"] == "BUY" else -1)
        pnl = pts * pos["lots"] * config.BANKNIFTY_LOT_SIZE

        if self.mode == "live":
            self.api.close_position(pos["direction"], pos["lots"])

        trade_rec = {
            "direction":  pos["direction"],
            "lots":       pos["lots"],
            "entry":      pos["entry"],
            "exit":       bn_ltp,
            "pts":        round(pts, 2),
            "pnl":        round(pnl, 2),
            "reason":     reason,
            "entry_time": pos["entry_time"],
            "exit_time":  datetime.now().strftime("%H:%M:%S"),
            "mode":       pos["mode"],
        }
        self.trades_today.append(trade_rec)
        self.day_realised   += pnl
        self.day_unrealised  = 0
        self.day_pnl         = self.day_realised
        self.position        = None

        emoji = "✅" if pnl > 0 else "❌"
        msg = (f"{emoji} EXIT BANKNIFTY | {reason}\n"
               f"Entry:{pos['entry']:.0f} → Exit:{bn_ltp:.0f} | {pts:+.0f} pts\n"
               f"P&L: ₹{pnl:+,.0f} | Mode: {pos['mode'].upper()}")
        self.notifier.send(msg, config.NOTIFY_EXIT)
        logger.info(f"Trade closed: {reason} | {pts:+.0f} pts | ₹{pnl:+,.0f}")

    def close_all(self, reason="manual"):
        if self.position:
            ltp = self.api.get_bn_futures_ltp() or self.position["entry"]
            self._close(reason, ltp)

    # -------------------------------------------------------------------------
    def reset_day(self):
        self.trades_today  = []
        self.trades_count  = 0
        self.day_pnl       = 0.0
        self.day_realised  = 0.0
        self.day_unrealised= 0.0
        self.position      = None
        logger.info("Day reset complete")

    def get_wins_losses(self):
        wins   = sum(1 for t in self.trades_today if t["pnl"] > 0)
        losses = sum(1 for t in self.trades_today if t["pnl"] <= 0)
        return wins, losses

    # -------------------------------------------------------------------------
    def to_dict(self):
        wins, losses = self.get_wins_losses()
        return {
            "mode":             self.mode,
            "lots":             self.lots,
            "auto_trade":       self.auto_trade,
            "has_position":     self.has_open_position(),
            "position":         self.position,
            "trades_count":     self.trades_count,
            "max_trades":       config.MAX_TRADES_PER_DAY,
            "day_pnl":          round(self.day_pnl, 2),
            "day_realised":     round(self.day_realised, 2),
            "day_unrealised":   round(self.day_unrealised, 2),
            "wins":             wins,
            "losses":           losses,
            "trades_today":     self.trades_today[-10:],   # last 10
            "margin_required":  round(self.margin_required, 0),
        }
