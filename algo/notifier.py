# =============================================================================
#  algo/notifier.py  —  WhatsApp alerts via CallMeBot
# =============================================================================
import requests, time
from loguru import logger
import config

class Notifier:
    def __init__(self):
        self._last_sent = {}      # throttle: topic -> timestamp
        self._throttle_sec = 60  # don't repeat same topic within 60s

    def send(self, message, enabled=True, topic=None):
        if not enabled:
            return
        if not config.WHATSAPP_PHONE or not config.WHATSAPP_API_KEY:
            return
        if config.WHATSAPP_API_KEY == "YOUR_CALLMEBOT_KEY":
            logger.debug(f"[WA stub] {message}")
            return

        # Throttle repeated messages on same topic
        if topic:
            last = self._last_sent.get(topic, 0)
            if time.time() - last < self._throttle_sec:
                return
            self._last_sent[topic] = time.time()

        try:
            url = (f"https://api.callmebot.com/whatsapp.php"
                   f"?phone={config.WHATSAPP_PHONE}"
                   f"&text={requests.utils.quote(message)}"
                   f"&apikey={config.WHATSAPP_API_KEY}")
            resp = requests.get(url, timeout=10)
            if resp.status_code == 200:
                logger.info(f"WhatsApp sent: {message[:60]}...")
            else:
                logger.warning(f"WhatsApp failed: {resp.status_code}")
        except Exception as e:
            logger.error(f"WhatsApp error: {e}")

    def daily_summary(self, trade_manager):
        wins, losses = trade_manager.get_wins_losses()
        msg = (f"📊 BANKNIFTY DAILY SUMMARY\n"
               f"Date: {__import__('datetime').datetime.now().strftime('%d-%b-%Y')}\n"
               f"Mode: {trade_manager.mode.upper()}\n"
               f"Trades: {trade_manager.trades_count} | W:{wins} L:{losses}\n"
               f"Day P&L: ₹{trade_manager.day_pnl:+,.0f}")
        self.send(msg, config.NOTIFY_SUMMARY, topic="daily_summary")

    def drawdown_alert(self, pct):
        msg = f"⚠️ DRAWDOWN ALERT\nDay drawdown: {pct:.1f}%\nReview positions immediately."
        self.send(msg, config.NOTIFY_DRAWDOWN, topic="drawdown")

    def near_signal(self, score, direction):
        msg = f"📡 NEAR SIGNAL\nScore: {score}/10 | Direction: {direction}\nMonitor BankNifty chart now."
        self.send(msg, config.NOTIFY_NEAR_SIG, topic="near_signal")
