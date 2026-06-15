# =============================================================================
#  algo/signal_engine.py  —  Signal scoring engine
# =============================================================================
from datetime import datetime, time as dtime
from loguru import logger
import config

class SignalEngine:
    def __init__(self, oi_engine):
        self.oi      = oi_engine
        self.or_high = 0.0     # Opening Range High (9:15–9:45 candles)
        self.or_low  = 0.0     # Opening Range Low
        self.vwap    = 0.0     # Running VWAP
        self._vwap_cum_tpv = 0.0   # cumulative typical price * volume
        self._vwap_cum_vol = 0.0   # cumulative volume
        self.or_set  = False   # Opening range confirmed?

        # Latest scores
        self.struct_score  = 0
        self.options_score = 0
        self.global_score  = 0
        self.total_score   = 0
        self.signal        = "NONE"   # BUY / SELL / NONE
        self.signal_reason = "Initialising..."
        self.conditions    = {}       # Individual condition results

    # -------------------------------------------------------------------------
    def update_vwap(self, candles_today):
        """Recalculate VWAP from today's candles."""
        self._vwap_cum_tpv = 0
        self._vwap_cum_vol = 0
        for c in candles_today:
            tp   = (c[2] + c[3] + c[4]) / 3   # (H+L+C)/3
            vol  = c[5] if c[5] else 1
            self._vwap_cum_tpv += tp * vol
            self._vwap_cum_vol += vol
        if self._vwap_cum_vol > 0:
            self.vwap = self._vwap_cum_tpv / self._vwap_cum_vol

    def set_opening_range(self, candles_today):
        """Set OR from 9:15 and 9:30 candles."""
        or_candles = []
        for c in candles_today:
            ts = datetime.strptime(c[0][:16], "%Y-%m-%d %H:%M")
            if ts.hour == 9 and ts.minute in (15, 30):
                or_candles.append(c)
        if len(or_candles) >= 1:
            self.or_high = max(c[2] for c in or_candles)
            self.or_low  = min(c[3] for c in or_candles)
            self.or_set  = True
            logger.info(f"Opening Range set: H={self.or_high} L={self.or_low}")

    # -------------------------------------------------------------------------
    def evaluate(self, candles_today, hdfcbank_pct, icicibank_pct):
        """
        Score all conditions and return signal.
        Called on every new 15min candle close.
        """
        if not candles_today or len(candles_today) < 2:
            self.signal_reason = "Waiting for candle data..."
            return "NONE"

        # Latest closed candle = index -1, previous = -2
        c1 = candles_today[-1]   # last closed
        c2 = candles_today[-2]   # one before

        price   = c1[4]   # close
        high1   = c1[2]
        low1    = c1[3]
        open1   = c1[1]
        close1  = c1[4]
        open2   = c2[1]
        close2  = c2[4]
        vol1    = c1[5]
        avg_vol = sum(c[5] for c in candles_today[-20:]) / min(len(candles_today), 20)

        oi    = self.oi
        conds = {}

        # =====================================================================
        # STRUCTURE (4 conditions) — max 4 points
        # =====================================================================
        # 1. Price broke above/below OR High/Low on candle close
        broke_or_high = self.or_set and close1 > self.or_high
        broke_or_low  = self.or_set and close1 < self.or_low
        conds["or_break"]    = {"bull": broke_or_high, "bear": broke_or_low,
                                 "val": f"OR H:{self.or_high:.0f} L:{self.or_low:.0f}"}

        # 2. Price vs PDH/PDL
        above_pdh = price > oi.pdh and oi.pdh > 0
        below_pdl = price < oi.pdl and oi.pdl > 0
        conds["pdh_pdl"]     = {"bull": above_pdh, "bear": below_pdl,
                                 "val": f"PDH:{oi.pdh:.0f} PDL:{oi.pdl:.0f}"}

        # 3. Price vs VWAP
        above_vwap = price > self.vwap and self.vwap > 0
        below_vwap = price < self.vwap and self.vwap > 0
        conds["vwap"]        = {"bull": above_vwap, "bear": below_vwap,
                                 "val": f"VWAP:{self.vwap:.0f}"}

        # 4. HDFC Bank + ICICI Bank both aligned
        hdfcbank_bull  = hdfcbank_pct  > 0.1
        hdfcbank_bear  = hdfcbank_pct  < -0.1
        icicibank_bull = icicibank_pct > 0.1
        icicibank_bear = icicibank_pct < -0.1
        constit_bull   = hdfcbank_bull and icicibank_bull
        constit_bear   = hdfcbank_bear and icicibank_bear
        conds["constituents"] = {"bull": constit_bull, "bear": constit_bear,
                                  "val": f"HDFC:{hdfcbank_pct:+.1f}% ICICI:{icicibank_pct:+.1f}%"}

        struct_bull = sum(1 for k,v in conds.items() if v["bull"])
        struct_bear = sum(1 for k,v in conds.items() if v["bear"])

        # =====================================================================
        # OPTIONS (4 conditions) — max 4 points
        # =====================================================================
        # 5. PCR — rising above 1.0 bullish, falling below 0.8 bearish
        pcr_bull = oi.pcr > 1.0
        pcr_bear = oi.pcr < 0.8
        conds["pcr"]         = {"bull": pcr_bull, "bear": pcr_bear,
                                 "val": f"PCR:{oi.pcr:.2f}"}

        # 6. Put OI increasing (new put writing = bullish)
        put_build_bull = oi.put_oi_change > 0
        call_build_bear= oi.call_oi_change > 0
        conds["oi_build"]    = {"bull": put_build_bull, "bear": call_build_bear,
                                 "val": f"ΔPut:{oi.put_oi_change:+.0f} ΔCall:{oi.call_oi_change:+.0f}"}

        # 7. Max Pain above/below price
        max_pain_bull = oi.max_pain > price and oi.max_pain > 0
        max_pain_bear = oi.max_pain < price and oi.max_pain > 0
        conds["max_pain"]    = {"bull": max_pain_bull, "bear": max_pain_bear,
                                 "val": f"MaxPain:{oi.max_pain:.0f}"}

        # 8. Volume surge on this candle
        vol_surge = vol1 > avg_vol * 1.3
        conds["volume"]      = {"bull": vol_surge and close1 > open1,
                                 "bear": vol_surge and close1 < open1,
                                 "val": f"Vol:{vol1:.0f} avg:{avg_vol:.0f}"}

        opts_bull = sum(1 for k in ["pcr","oi_build","max_pain","volume"] if conds[k]["bull"])
        opts_bear = sum(1 for k in ["pcr","oi_build","max_pain","volume"] if conds[k]["bear"])

        # =====================================================================
        # GLOBAL (2 conditions) — max 2 points
        # =====================================================================
        # 9. Gift Nifty / Nifty direction
        gift_bull = oi.gift_nifty_chg > 0
        gift_bear = oi.gift_nifty_chg < 0
        conds["gift"]        = {"bull": gift_bull, "bear": gift_bear,
                                 "val": f"Gift:{oi.gift_nifty_chg:+.1f}%"}

        # 10. US 10Y yield direction (down = bullish for markets)
        yield_bull = oi.us10y_chg < 0
        yield_bear = oi.us10y_chg > 0
        conds["us10y"]       = {"bull": yield_bull, "bear": yield_bear,
                                 "val": f"10Y:{oi.us10y_chg:+.2f}%"}

        global_bull = sum(1 for k in ["gift","us10y"] if conds[k]["bull"])
        global_bear = sum(1 for k in ["gift","us10y"] if conds[k]["bear"])

        # =====================================================================
        # TRIGGER — mandatory: breakout candle close + volume surge
        # =====================================================================
        trigger_bull = broke_or_high and vol_surge
        trigger_bear = broke_or_low  and vol_surge

        # =====================================================================
        # TOTAL SCORE
        # =====================================================================
        total_bull = struct_bull + opts_bull + global_bull
        total_bear = struct_bear + opts_bear + global_bear

        # Store scores
        self.struct_score  = max(struct_bull, struct_bear)
        self.options_score = max(opts_bull, opts_bear)
        self.global_score  = max(global_bull, global_bear)
        self.conditions    = conds

        # Determine signal
        if total_bull >= config.SCORE_THRESHOLD and trigger_bull:
            self.total_score   = total_bull
            self.signal        = "BUY"
            self.signal_reason = (f"BUY | Score {total_bull}/10 | "
                                  f"Struct:{struct_bull}/4 Opts:{opts_bull}/4 Global:{global_bull}/2 | "
                                  f"OR breakout ✓ Volume surge ✓")
        elif total_bear >= config.SCORE_THRESHOLD and trigger_bear:
            self.total_score   = total_bear
            self.signal        = "SELL"
            self.signal_reason = (f"SELL | Score {total_bear}/10 | "
                                  f"Struct:{struct_bear}/4 Opts:{opts_bear}/4 Global:{global_bear}/2 | "
                                  f"OR breakdown ✓ Volume surge ✓")
        else:
            best_score = max(total_bull, total_bear)
            self.total_score   = best_score
            self.signal        = "NONE"
            if not self.or_set:
                self.signal_reason = "Waiting for opening range (9:45 AM)"
            elif not vol_surge:
                self.signal_reason = f"Watching | Score {best_score}/10 | No volume surge yet"
            elif not (broke_or_high or broke_or_low):
                self.signal_reason = f"Watching | Score {best_score}/10 | No OR breakout yet"
            else:
                self.signal_reason = f"Watching | Score {best_score}/10 | Need {config.SCORE_THRESHOLD}/10"

        logger.info(self.signal_reason)
        return self.signal

    # -------------------------------------------------------------------------
    def get_session(self):
        """Return current trading session name."""
        now = datetime.now().time()
        if   now < dtime(9, 15):  return "pre_market"
        elif now < dtime(9, 45):  return "opening_range"
        elif now < dtime(11, 30): return "window1"
        elif now < dtime(13, 0):  return "lunch"
        elif now < dtime(14, 30): return "window2"
        elif now < dtime(15, 0):  return "closing"
        else:                     return "closed"

    def can_trade(self):
        """Return True if current time is in a valid trading window."""
        s = self.get_session()
        return s in ("window1", "window2")

    def to_dict(self):
        return {
            "struct_score":  self.struct_score,
            "options_score": self.options_score,
            "global_score":  self.global_score,
            "total_score":   self.total_score,
            "signal":        self.signal,
            "signal_reason": self.signal_reason,
            "session":       self.get_session(),
            "can_trade":     self.can_trade(),
            "or_high":       self.or_high,
            "or_low":        self.or_low,
            "vwap":          round(self.vwap, 2),
            "conditions":    self.conditions,
        }
