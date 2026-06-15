# =============================================================================
#  algo/angel_client.py  —  Angel One SmartAPI wrapper
# =============================================================================
import pyotp, time, sys
from datetime import datetime, timedelta
from loguru import logger

try:
    from SmartApi import SmartConnect
except ImportError:
    logger.error("smartapi-python not installed. Run: pip3 install smartapi-python")
    sys.exit(1)

import config

# BankNifty NSE/NFO token (update if Angel changes it)
BANKNIFTY_TOKEN = "26009"   # BankNifty index token (NSE)
HDFCBANK_TOKEN  = "1333"    # HDFC Bank NSE token
ICICIBANK_TOKEN = "4963"    # ICICI Bank NSE token

class AngelClient:
    def __init__(self):
        self.api        = None
        self.feed_token = None
        self.jwt_token  = None
        self._connected = False
        self._bn_fut_token  = None
        self._bn_fut_symbol = None

    # -------------------------------------------------------------------------
    def connect(self):
        """Login to Angel SmartAPI using TOTP."""
        try:
            self.api = SmartConnect(api_key=config.ANGEL_API_KEY)
            totp     = pyotp.TOTP(config.ANGEL_TOTP_SECRET).now()
            data     = self.api.generateSession(
                            config.ANGEL_CLIENT_ID,
                            config.ANGEL_PASSWORD,
                            totp)
            if data["status"]:
                self.jwt_token  = data["data"]["jwtToken"]
                self.feed_token = self.api.getfeedToken()
                self._connected = True
                logger.info("Angel SmartAPI connected successfully")
                self._resolve_bn_futures()
                return True
            else:
                logger.error(f"Login failed: {data}")
                return False
        except Exception as e:
            logger.error(f"Angel connect error: {e}")
            return False

    def is_connected(self):
        return self._connected

    # -------------------------------------------------------------------------
    def _resolve_bn_futures(self):
        """Find nearest weekly BankNifty futures token and symbol."""
        expiry  = self._nearest_thursday()
        symbol  = f"BANKNIFTY{expiry.strftime('%d%b%Y').upper()}FUT"
        # Search in instrument list for the token
        try:
            instruments = self.api.searchScrip("NFO", "BANKNIFTY")
            for inst in instruments.get("data", []):
                if inst.get("tradingSymbol", "").startswith(symbol[:14]):
                    self._bn_fut_token  = inst["symboltoken"]
                    self._bn_fut_symbol = inst["tradingSymbol"]
                    logger.info(f"BankNifty futures: {self._bn_fut_symbol} | token: {self._bn_fut_token}")
                    return
            logger.warning(f"Could not resolve BN futures token for {symbol}. Using fallback.")
            self._bn_fut_symbol = symbol
        except Exception as e:
            logger.error(f"Resolve futures error: {e}")

    def _nearest_thursday(self):
        """Return nearest upcoming Thursday (weekly expiry)."""
        today = datetime.now()
        days  = (3 - today.weekday()) % 7   # 3 = Thursday
        if days == 0 and today.hour >= 15 and today.minute >= 30:
            days = 7   # Roll to next week after 3:30 PM
        return today + timedelta(days=days)

    # -------------------------------------------------------------------------
    def get_ltp(self, exchange, token, symbol):
        """Fetch last traded price."""
        try:
            data = self.api.ltpData(exchange, symbol, token)
            if data["status"]:
                return data["data"]["ltp"]
        except Exception as e:
            logger.error(f"LTP error {symbol}: {e}")
        return None

    def get_banknifty_ltp(self):
        return self.get_ltp("NSE", BANKNIFTY_TOKEN, "NIFTY BANK")

    def get_hdfcbank_ltp(self):
        return self.get_ltp("NSE", HDFCBANK_TOKEN, "HDFC BANK")

    def get_icicibank_ltp(self):
        return self.get_ltp("NSE", ICICIBANK_TOKEN, "ICICI BANK")

    def get_bn_futures_ltp(self):
        if self._bn_fut_token:
            return self.get_ltp("NFO", self._bn_fut_token, self._bn_fut_symbol)
        return None

    # -------------------------------------------------------------------------
    def get_candles(self, interval="FIFTEEN_MINUTE", from_date=None, to_date=None):
        """Fetch M15 historical candles for BankNifty index."""
        if not from_date:
            from_date = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
        if not to_date:
            to_date = datetime.now().strftime("%Y-%m-%d %H:%M")
        try:
            params = {
                "exchange":    "NSE",
                "symboltoken": BANKNIFTY_TOKEN,
                "interval":    interval,
                "fromdate":    from_date,
                "todate":      to_date
            }
            data = self.api.getCandleData(params)
            if data["status"] and data["data"]:
                # Returns list of [timestamp, open, high, low, close, volume]
                return data["data"]
        except Exception as e:
            logger.error(f"Candle fetch error: {e}")
        return []

    # -------------------------------------------------------------------------
    def get_option_chain(self, expiry_date=None):
        """Fetch BankNifty option chain for OI / PCR calculation."""
        if not expiry_date:
            expiry_date = self._nearest_thursday().strftime("%d%b%Y").upper()
        try:
            data = self.api.optionGreek({
                "name":        "BANKNIFTY",
                "expirydate":  expiry_date
            })
            if data["status"]:
                return data["data"]
        except Exception as e:
            logger.error(f"Option chain error: {e}")
        return []

    # -------------------------------------------------------------------------
    def get_margin(self, lots, trade_type="BUY"):
        """Calculate margin required for given lots of BankNifty futures."""
        if not self._bn_fut_token:
            # Return estimated margin: ~₹40,000 per lot (approximate NRML margin)
            return lots * 40000
        try:
            qty  = lots * config.BANKNIFTY_LOT_SIZE
            data = self.api.getMarginApi({
                "positions": [{
                    "exchange":    "NFO",
                    "qty":         str(qty),
                    "price":       "0",
                    "productType": "CARRYFORWARD",
                    "token":       self._bn_fut_token,
                    "tradeType":   trade_type
                }]
            })
            if data["status"]:
                return float(data["data"].get("totalMarginRequired", lots * 40000))
        except Exception as e:
            logger.error(f"Margin calc error: {e}")
        return lots * 40000   # fallback estimate

    # -------------------------------------------------------------------------
    def place_order(self, direction, lots, sl_price, tp_price):
        """Place a live BankNifty futures order."""
        if not self._bn_fut_token or not self._bn_fut_symbol:
            logger.error("Futures token not resolved — cannot place order")
            return None
        try:
            qty       = lots * config.BANKNIFTY_LOT_SIZE
            order_type= "BUY" if direction == "BUY" else "SELL"
            params    = {
                "variety":          "NORMAL",
                "tradingsymbol":    self._bn_fut_symbol,
                "symboltoken":      self._bn_fut_token,
                "transactiontype":  order_type,
                "exchange":         "NFO",
                "ordertype":        "MARKET",
                "producttype":      "CARRYFORWARD",
                "duration":         "DAY",
                "quantity":         str(qty)
            }
            resp = self.api.placeOrder(params)
            if resp["status"]:
                logger.info(f"Order placed: {order_type} {lots} lots | ID: {resp['data']['orderid']}")
                return resp["data"]["orderid"]
            else:
                logger.error(f"Order failed: {resp}")
        except Exception as e:
            logger.error(f"Place order error: {e}")
        return None

    def close_position(self, direction, lots):
        """Close existing position (reverse direction)."""
        close_dir = "SELL" if direction == "BUY" else "BUY"
        return self.place_order(close_dir, lots, 0, 0)

    # -------------------------------------------------------------------------
    def get_positions(self):
        """Get current open positions."""
        try:
            data = self.api.position()
            if data["status"]:
                return [p for p in (data["data"] or [])
                        if "BANKNIFTY" in p.get("tradingsymbol","") and int(p.get("netqty","0")) != 0]
        except Exception as e:
            logger.error(f"Position fetch error: {e}")
        return []

    def terminate(self):
        try:
            self.api.terminateSession(config.ANGEL_CLIENT_ID)
        except:
            pass
        self._connected = False
        logger.info("Angel session terminated")
