# BankNifty Algo — Setup & Run Guide

## First time setup (Mac Terminal)

```bash
# 1. Install dependencies
cd ~/Downloads/banknifty_algo
pip3 install -r requirements.txt

# 2. Edit config.py with your credentials
open -e config.py

# 3. Run the algo
python3 main.py

# 4. Open dashboard in browser
# http://127.0.0.1:5000
```

## config.py — Fill these before running

| Key | Where to get it |
|---|---|
| ANGEL_CLIENT_ID | Your Angel One login ID |
| ANGEL_PASSWORD | Your Angel One password |
| ANGEL_API_KEY | smartapi.angelbroking.com → My Apps |
| ANGEL_TOTP_SECRET | Angel One app → Profile → Enable TOTP → copy Base32 secret |
| WHATSAPP_PHONE | Your number with country code e.g. 919876543210 |
| WHATSAPP_API_KEY | Send "I allow callmebot to send me messages" to +34 644 52 74 97 on WhatsApp |

## WhatsApp setup (one time, 2 minutes)
1. Save +34 644 52 74 97 in your contacts as "CallMeBot"
2. Send: `I allow callmebot to send me messages`
3. You get an API key back — paste it in config.py

## Architecture

```
main.py
├── AlgoLoop        (every 5s) — signal scoring, auto-trade
├── ChartThread     (every 15s) — fetches M15 candles for chart
├── OIThread        (every 3m)  — fetches option chain, PCR, Max Pain
├── GlobalThread    (every 5m)  — fetches US10Y, DXY, Crude via yfinance
└── Dashboard       (always)    — Flask web server at localhost:5000
```

## Running without Angel credentials (demo mode)
Just run `python3 main.py` without filling config.py.
The dashboard loads in demo mode with no live data.

## To stop the algo
Press Ctrl+C in Terminal.
