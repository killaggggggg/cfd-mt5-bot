# Hermes Ops Skill: CFD MT5 Bot (`http://127.0.0.1:8787`)

Use this guide when the user asks you (Hermes on the VPS) to check, configure, backtest, start, stop, or manage their MetaTrader 5 trading bot (`cfd-mt5-bot`).

The Operation Center REST API runs locally on the VPS at `http://127.0.0.1:8787`.

## Quick Health & Status Check
- **Health:** `curl -s http://127.0.0.1:8787/api/health`
- **Full Overview (Account Equity/Balance, Bot Running State, Open Positions, Active Strategy):**
  `curl -s http://127.0.0.1:8787/api/overview`
- **Recent Logs:**
  `curl -s "http://127.0.0.1:8787/api/logs?limit=30"`
- **Order / Forward Journal History:**
  `curl -s "http://127.0.0.1:8787/api/orders/history?limit=20"`

## Start / Stop / Single Evaluation
- **Start Bot Loop:**
  `curl -s -X POST http://127.0.0.1:8787/api/bot/start`
- **Stop Bot Loop (Emergency Kill Switch):**
  `curl -s -X POST http://127.0.0.1:8787/api/bot/stop`
- **Run One Evaluation Cycle Now:**
  `curl -s -X POST http://127.0.0.1:8787/api/bot/evaluate-once`

## Strategy Management (`AMTVolumeProfile`)
- **List Available Strategies & Parameters:**
  `curl -s http://127.0.0.1:8787/api/strategies`
- **Switch Active Strategy to AMT Volume Profile:**
  ```bash
  curl -s -X PUT http://127.0.0.1:8787/api/strategies/active \
    -H "Content-Type: application/json" \
    -d '{"strategy_name":"AMTVolumeProfile","params":{"regime_mode":0,"profile_lookback_bars":144,"trade_start_hour_utc":12,"trade_end_hour_utc":21}}'
  ```
- **Run Strategy Backtest:**
  ```bash
  curl -s -X POST http://127.0.0.1:8787/api/strategies/backtest \
    -H "Content-Type: application/json" \
    -d '{"strategy_name":"AMTVolumeProfile","symbol":"USTECc","timeframe":"M5","bars":1500}'
  ```

## Config & Dry-Run Toggle
- **Get Current Config:**
  `curl -s http://127.0.0.1:8787/api/config`
- **Switch Symbol / Timeframe / Dry-Run Mode (example: `USTECc` on `M5`, `dry_run=true`):**
  ```bash
  curl -s -X PUT http://127.0.0.1:8787/api/config \
    -H "Content-Type: application/json" \
    -d '{"symbol":"USTECc","timeframe":"M5","dry_run":true}'
  ```

## Position & News Management
- **Move Position SL to Break-Even:**
  `curl -s -X POST http://127.0.0.1:8787/api/positions/<TICKET>/breakeven`
- **Close Open Position:**
  `curl -s -X POST http://127.0.0.1:8787/api/positions/<TICKET>/close`
- **Check Upcoming High-Impact News & Holidays:**
  `curl -s http://127.0.0.1:8787/api/news-intelligence`

## Safety Rules for Hermes
1. Never set `dry_run: false` or close live positions without explicit user confirmation on Telegram.
2. Always report `dry_run` status (`true` = simulation vs `false` = live money) when summarizing `/api/overview`.
3. If the user says "หยุดบอท" / "stop bot" / "kill", call `POST /api/bot/stop` immediately and confirm.
