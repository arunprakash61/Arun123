# =============================================================================
#  algo/oi_engine.py  —  OI tracking, PCR, Max Pain
# =============================================================================
import yfinance as yf
from datetime import datetime, timedelta
from loguru import logger
import config

class OIEngine:
    def __init__(self, angel_client):
        self.api         = angel_client
        self.pcr         = 1.0
        self.put_oi      = 0
        self.call_oi     = 0
        self.put_oi_change  = 0
        self.call_oi_change = 0
        self.max_pain    = 0
        self.atm_strike  = 0
        self._prev_put_oi  = 0
        self._prev_call_oi = 0

        # Global cues
        self.gift_nifty_chg = 0.0      # % change
        self.us10y_chg      = 0.0      # direction: +1 up, -1 down
        self.dxy_chg        = 0.0
        self.crude_chg      = 0.0
        self.fii_net        = "UNKNOWN" # NET LONG / NET SHORT / FLAT

        # Previous day levels
        self.pdh = 0.0
        self.pdl = 0.0
        self.pdc = 0.0
        self.cpr_top = 0.0
        self.cpr_bot = 0.0
        self.cpr_width = 0.0

    # -------------------------------------------------------------------------
    def refresh_oi(self):
        """Fetch option chain and calculate PCR, Max Pain. Runs every 3 min."""
        try:
            bn_ltp   = self.api.get_banknifty_ltp() or 50000
            atm      = round(bn_ltp / 100) * 100
            self.atm_strike = atm
            chain    = self.api.get_option_chain()
            if not chain:
                logger.warning("Empty option chain — using last values")
                return

            # ATM ± 5 strikes weighted PCR
            strikes = [atm + i * 100 for i in range(-5, 6)]
            tot_put = tot_call = 0.0
            pain    = {}

            for row in chain:
                try:
                    strike = float(row.get("strikePrice", 0))
                    opt    = row.get("optionType", "")
                    oi     = float(row.get("openInterest", 0))
                    weight = max(0, 1.0 - abs(strike - atm) / 500)

                    if strike in strikes:
                        if opt == "PE":
                            tot_put  += oi * weight
                        elif opt == "CE":
                            tot_call += oi * weight

                    # Max pain: sum of losses for all strikes at each expiry price
                    if strike not in pain:
                        pain[strike] = {"pe_oi": 0, "ce_oi": 0}
                    if opt == "PE":
                        pain[strike]["pe_oi"] = oi
                    elif opt == "CE":
                        pain[strike]["ce_oi"] = oi
                except:
                    continue

            # Store OI change
            self._prev_put_oi  = self.put_oi
            self._prev_call_oi = self.call_oi
            self.put_oi        = tot_put
            self.call_oi       = tot_call
            self.put_oi_change = self.put_oi  - self._prev_put_oi
            self.call_oi_change= self.call_oi - self._prev_call_oi
            self.pcr           = round(tot_put / tot_call, 3) if tot_call > 0 else 1.0

            # Calculate max pain
            if pain:
                best_strike = min(pain, key=lambda s: self._pain_value(s, pain))
                self.max_pain = best_strike

            logger.debug(f"OI refresh: PCR={self.pcr} ATM={atm} MaxPain={self.max_pain}")

        except Exception as e:
            logger.error(f"OI refresh error: {e}")

    def _pain_value(self, price, pain):
        total = 0
        for strike, oi in pain.items():
            # Put holders lose when price > strike
            if price > strike:
                total += oi["pe_oi"] * (price - strike)
            # Call holders lose when price < strike
            if price < strike:
                total += oi["ce_oi"] * (strike - price)
        return total

    # -------------------------------------------------------------------------
    def refresh_global(self):
        """Fetch global cues from Yahoo Finance. Runs every 5 min."""
        try:
            tickers = {"US10Y": "^TNX", "DXY": "DX-Y.NYB", "CRUDE": "CL=F", "GIFTNIFTY": "^NSEI"}
            results = {}
            for name, sym in tickers.items():
                try:
                    tk   = yf.Ticker(sym)
                    hist = tk.history(period="2d", interval="1d")
                    if len(hist) >= 2:
                        prev  = hist["Close"].iloc[-2]
                        curr  = hist["Close"].iloc[-1]
                        results[name] = round((curr - prev) / prev * 100, 2)
                    else:
                        results[name] = 0.0
                except:
                    results[name] = 0.0

            self.us10y_chg  = results["US10Y"]
            self.dxy_chg    = results["DXY"]
            self.crude_chg  = results["CRUDE"]
            self.gift_nifty_chg = results["GIFTNIFTY"]
            logger.debug(f"Global: US10Y={self.us10y_chg}% DXY={self.dxy_chg}% Crude={self.crude_chg}%")
        except Exception as e:
            logger.error(f"Global refresh error: {e}")

    # -------------------------------------------------------------------------
    def refresh_prev_day(self, candles):
        """Calculate PDH, PDL, PDC and CPR from yesterday's candles."""
        try:
            today = datetime.now().date()
            prev_candles = [c for c in candles
                            if datetime.strptime(c[0][:10], "%Y-%m-%d").date() < today]
            if not prev_candles:
                return
            self.pdh = max(c[2] for c in prev_candles)   # high index = 2
            self.pdl = min(c[3] for c in prev_candles)   # low  index = 3
            self.pdc = prev_candles[-1][4]                # last close = 4

            pivot         = (self.pdh + self.pdl + self.pdc) / 3
            self.cpr_bot  = (self.pdh + self.pdl) / 2
            self.cpr_top  = (pivot - self.cpr_bot) + pivot
            self.cpr_width= round(self.cpr_top - self.cpr_bot, 2)
            logger.debug(f"PDH={self.pdh} PDL={self.pdl} CPR width={self.cpr_width}")
        except Exception as e:
            logger.error(f"Prev day calc error: {e}")

    # -------------------------------------------------------------------------
    def to_dict(self):
        return {
            "pcr":            self.pcr,
            "put_oi":         self.put_oi,
            "call_oi":        self.call_oi,
            "put_oi_change":  self.put_oi_change,
            "call_oi_change": self.call_oi_change,
            "max_pain":       self.max_pain,
            "atm_strike":     self.atm_strike,
            "gift_nifty_chg": self.gift_nifty_chg,
            "us10y_chg":      self.us10y_chg,
            "dxy_chg":        self.dxy_chg,
            "crude_chg":      self.crude_chg,
            "fii_net":        self.fii_net,
            "pdh":            self.pdh,
            "pdl":            self.pdl,
            "pdc":            self.pdc,
            "cpr_top":        self.cpr_top,
            "cpr_bot":        self.cpr_bot,
            "cpr_width":      self.cpr_width,
        }
