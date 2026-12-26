# BTC Radar Adaptive TP1 — Render demo-only server port

- `ORIGINAL_BTC_Radar_Adaptive_TP1.html` is an unchanged copy of the original browser bot.
- `app.py` ports its 1H/15m/5m weighted indicator voting, RSI/EMA/MACD, ATR and volume filters, single-position paper trading, 1% TP and 0.5% SL **sampled at scan time**, fees 0.05% each side, $250 starting equity and 2x maximum notional.
- `index.html` is the matching dashboard, now using read-only `/api/state` generated on the server.
- No exchange keys or real trading endpoints exist. No order execution.
- **Not tested for profitability.** Simulated fills can differ from market reality. Fees/funding/slippage/liquidation are not fully modeled.
- **Render Free is not suitable for uninterrupted overnight trading:** free web services sleep after inactivity, and their files/state are ephemeral. Reboots/redeploys reset account history to $250. This application does not send keep-alive traffic to prevent sleeping.

## Run locally

```bash
python app.py
# visit http://localhost:10000
```

## Deploy on Render (if a GitHub repository exists)

1. Upload the files in this folder to the repository root (without zipping them).
2. Create a new Render **Web Service**, select that repo. Choose **Python**, plan **Free**, `Build Command` = `echo no-dependencies`, `Start Command` = `python app.py`, `Health Check Path` = `/healthz`.
3. After deploy, visit the assigned `https://...onrender.com` URL. The scanner starts automatically whenever the service runs.

No external Python dependencies. Scan every 10 seconds when awake. Public Binance Futures candles must be accessible from Render; unavailable access results in OFFLINE/no new trades.
