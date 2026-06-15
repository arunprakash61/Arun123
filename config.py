# =============================================================================
#  config.py  —  Fill your credentials and preferences before running
# =============================================================================

# --- Angel One SmartAPI credentials -----------------------------------------
ANGEL_CLIENT_ID   = "R769589"      # e.g. "A123456"
ANGEL_PASSWORD    = "3$PSc57M2zLm"        # Angel One login password
ANGEL_API_KEY     = "YOUR_API_KEY"         # From smartapi.angelbroking.com
ANGEL_TOTP_SECRET = "QKWTSGFHYPHNWHQBL7JTEEM65Y"    # Base32 secret from Angel TOTP setup

# --- WhatsApp alerts (CallMeBot — free) -------------------------------------
# Setup: Send "I allow callmebot to send me messages" to +34 644 52 74 97
WHATSAPP_PHONE    = "919876543210"         # Your number with country code, no +
WHATSAPP_API_KEY  = "YOUR_CALLMEBOT_KEY"  # API key received from CallMeBot

# --- Trading parameters -----------------------------------------------------
DEFAULT_LOTS        = 1                   # Default lots (1 lot = 15 units)
BANKNIFTY_LOT_SIZE  = 15                  # BankNifty futures lot size
MAX_TRADES_PER_DAY  = 3                   # Max new trades per day
SCORE_THRESHOLD     = 7                   # Min score out of 10 to enter trade

# --- Session timings (IST 24hr) ---------------------------------------------
WINDOW1_START  = "09:45"
WINDOW1_END    = "11:30"
WINDOW2_START  = "13:00"
WINDOW2_END    = "14:30"
FORCE_CLOSE    = "15:00"

# --- Risk / trade parameters ------------------------------------------------
CAPITAL            = 500000              # Capital in INR for P&L display
SL_POINTS          = 100                 # Stop loss in BankNifty points
TARGET_POINTS      = 200                 # Target in points (2:1 RR)
TRAIL_ACTIVATE_PTS = 100                 # Trail activates after x pts profit
TRAIL_DISTANCE_PTS = 50                  # Trail gap in points

# --- Notification toggles ---------------------------------------------------
NOTIFY_ENTRY    = True
NOTIFY_EXIT     = True
NOTIFY_NEAR_SIG = True      # Score >= 6 approaching signal
NOTIFY_SUMMARY  = True
NOTIFY_DRAWDOWN = True
NOTIFY_SESSION  = False

# --- Dashboard --------------------------------------------------------------
DASHBOARD_PORT = 5000
DASHBOARD_HOST = "127.0.0.1"

# --- Refresh intervals (seconds) -------------------------------------------
CHART_REFRESH  = 15
OI_REFRESH     = 180
GLOBAL_REFRESH = 300
