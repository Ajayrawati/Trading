import ccxt
import pandas as pd
import numpy as np
import time
from datetime import datetime

# =========================
# BINANCE TESTNET SETUP
# =========================
exchange = ccxt.binance({
    'apiKey': '6yb5sCvfv9VzcscoVsMg6TkYzyci5gAupt3ADSpRzQz14ZoO7qbDEVh8R0f3QT9l',
    'secret': 'nld6CcFB59u3iIxiYY3Eo87dG3GrrhrjZkuQLhxJRZd5QR9RCCTb2OjcGxQoPkej',
    'enableRateLimit': True
})
exchange.set_sandbox_mode(True)  # Testnet

symbol = 'BTC/USDT'
timeframe = '5m'

# =========================
# STRATEGY SETTINGS
# =========================
risk_per_trade = 0.01
MAX_LEVERAGE = 5
Z_ENTRY = 2.0
SL_ATR = 0.4
TP_ATR = 1.6
FEE = 0.0004
SLIPPAGE = 0.0002
COOLDOWN = 10
MIN_HOLD = 3
balance_info = exchange.fetch_balance()
initial_balance = balance_info['total']['USDT'] 
balance = initial_balance

# =========================
# POSITION STATE
# =========================
position = None
entry_price = 0
sl = 0
tp = 0
entry_index = 0
position_size = 0
last_trade_time = None
trade_id = 1
trade_log = []
equity_curve = []

# =========================
# FUNCTIONS
# =========================
def fetch_candles():
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=500)
    df = pd.DataFrame(ohlcv, columns=['time', 'open', 'high', 'low', 'close', 'volume'])
    df['time'] = pd.to_datetime(df['time'], unit='ms')
    df.set_index('time', inplace=True)
    return df

def calculate_indicators(df):
    df["mean"] = df["close"].rolling(20).mean()
    df["std"] = df["close"].rolling(20).std()
    df["z"] = (df["close"] - df["mean"]) / df["std"]
    df["high_low"] = df["high"] - df["low"]
    df["high_close"] = np.abs(df["high"] - df["close"].shift())
    df["low_close"] = np.abs(df["low"] - df["close"].shift())
    df["tr"] = df[["high_low", "high_close", "low_close"]].max(axis=1)
    df["atr"] = df["tr"].rolling(14).mean()
    df["ma50"] = df["close"].rolling(50).mean()
    df["trend"] = abs(df["close"] - df["ma50"]) / df["ma50"]
    df["vol_ma"] = df["volume"].rolling(20).mean()
    df["vol_spike"] = df["volume"] > 1.2 * df["vol_ma"]
    return df

def place_order(side, size):
    try:
        order = exchange.create_order(symbol=symbol, type='market', side=side, amount=size)
        return order
    except Exception as e:
        print("Order failed:", e)
        return None

# =========================
# LIVE TRADING LOOP
# =========================
while True:
    try:
        df = fetch_candles()
        df = calculate_indicators(df)
        row = df.iloc[-1]
        current_price = row['close']
        equity_curve.append(balance)

        if np.isnan(row["atr"]) or np.isnan(row["z"]):
            time.sleep(60)
            continue

        now = datetime.utcnow()
        cooldown_passed = not last_trade_time or (now - last_trade_time).seconds >= COOLDOWN*60

        # =========================
        # ENTRY LOGIC
        # =========================
        if position is None and cooldown_passed:
            direction = None
            if row["z"] < -Z_ENTRY and row["trend"] < 0.015 and row["vol_spike"]:
                direction = "long"
            elif row["z"] > Z_ENTRY and row["trend"] < 0.015 and row["vol_spike"]:
                direction = "short"

            if direction:
                entry_price = current_price
                if direction == "long":
                    sl = entry_price - SL_ATR * row["atr"]
                    tp = entry_price + TP_ATR * row["atr"]
                else:
                    sl = entry_price + SL_ATR * row["atr"]
                    tp = entry_price - TP_ATR * row["atr"]

                stop_distance = abs(entry_price - sl)
                risk_amount = balance * risk_per_trade
                position_size = risk_amount / stop_distance
                max_affordable = balance / entry_price
                position_size = min(position_size, max_affordable, (balance*MAX_LEVERAGE)/entry_price)

                if position_size > 0:
                    side = "buy" if direction == "long" else "sell"
                    order = place_order(side, position_size)
                    if order:
                        position = direction
                        last_trade_time = now
                        entry_index = len(df)-1
                        print(f"\n{now} | ENTERED {position.upper()} | Size: {position_size:.6f} | Price: {entry_price:.2f}")
                        print(f"SL: {sl:.2f} | TP: {tp:.2f}")

        # =========================
        # EXIT LOGIC
        # =========================
        elif position is not None:
            exit_trade = False
            if position == "long" and (row["low"] <= sl or row["high"] >= tp):
                exit_price = sl if row["low"] <= sl else tp
                exit_trade = True
            elif position == "short" and (row["high"] >= sl or row["low"] <= tp):
                exit_price = sl if row["high"] >= sl else tp
                exit_trade = True

            if exit_trade:
                side = "sell" if position == "long" else "buy"
                order = place_order(side, position_size)
                if order:
                    # Slippage & PnL
                    if position == "long":
                        exit_price *= (1 - SLIPPAGE)
                        pnl = (exit_price - entry_price) * position_size
                    else:
                        exit_price *= (1 + SLIPPAGE)
                        pnl = (entry_price - exit_price) * position_size

                    fee = (entry_price + exit_price) * position_size * FEE
                    pnl -= fee
                    balance += pnl

                    trade_log.append({
                        "Trade_ID": trade_id,
                        "Entry_Date": df.index[entry_index],
                        "Exit_Date": df.index[-1],
                        "Direction": position,
                        "Entry_Price": entry_price,
                        "Exit_Price": exit_price,
                        "Position_Size": position_size,
                        "Profit": pnl,
                        "Equity_After_Trade": balance
                    })
                    trade_id += 1

                    print(f"{now} | EXITED {position.upper()} | Exit Price: {exit_price:.2f} | PnL: {pnl:.2f} | Balance: {balance:.2f}\n")
                    position = None

        # =========================
        # LIVE DASHBOARD
        # =========================
        unrealized_pnl = 0
        if position:
            if position == "long":
                unrealized_pnl = (current_price - entry_price) * position_size
            else:
                unrealized_pnl = (entry_price - current_price) * position_size

        print(f"----- {datetime.utcnow()} -----")
        print(f"Price: {current_price:.2f} | Balance: {balance:.2f} | Position: {position} | Size: {position_size:.6f} | Unrealized PnL: {unrealized_pnl:.2f}")
        print(f"SL: {sl:.2f} | TP: {tp:.2f}")
        print(f"Open Trades Logged: {len(trade_log)}")
        print("-----------------------------\n")

        # Save log
        if trade_log:
            pd.DataFrame(trade_log).to_csv("trade_log_testnet_live.csv", index=False)

        # Wait for next candle
        time.sleep(60)

    except Exception as e:
        print("Error:", e)
        time.sleep(60)