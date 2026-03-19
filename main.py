import ccxt
import pandas as pd
import numpy as np
import time
from datetime import datetime
import os

# =========================
# LOG SETUP
# =========================
if not os.path.exists("Live_Log"):
    os.makedirs("Live_Log")

log_file = "Live_Log/log1.csv"

def log_trade(data):
    file_exists = os.path.isfile(log_file)
    pd.DataFrame([data]).to_csv(
        log_file,
        mode='a',
        header=not file_exists,
        index=False
    )

def clear():
    os.system('cls' if os.name == 'nt' else 'clear')

# =========================
# BINANCE TESTNET
# =========================
exchange = ccxt.binance({
    'apiKey': '6yb5sCvfv9VzcscoVsMg6TkYzyci5gAupt3ADSpRzQz14ZoO7qbDEVh8R0f3QT9l',
    'secret': 'nld6CcFB59u3iIxiYY3Eo87dG3GrrhrjZkuQLhxJRZd5QR9RCCTb2OjcGxQoPkej',
    'enableRateLimit': True
})
exchange.set_sandbox_mode(True)

symbol = 'BTC/USDT'
timeframe = '5m'

# 🔥 LOAD MARKET RULES
markets = exchange.load_markets()
market = markets[symbol]

min_amount = market['limits']['amount']['min']
precision = market['precision']['amount']

# =========================
# STRATEGY SETTINGS
# =========================
risk_per_trade = 0.015
Z_ENTRY = 2.0
SL_ATR = 0.4
TP_ATR = 1.6
FEE = 0.0004
COOLDOWN = 10

# =========================
# STATE
# =========================
position = None
entry_price = 0
sl = 0
tp = 0
position_size = 0
last_trade_time = None

total_trades = 0
total_realized_pnl = 0

# =========================
# FUNCTIONS
# =========================
def fetch_candles():
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=100)
    df = pd.DataFrame(ohlcv, columns=['time','open','high','low','close','volume'])
    df['time'] = pd.to_datetime(df['time'], unit='ms')
    df.set_index('time', inplace=True)
    return df

def indicators(df):
    df["mean"] = df["close"].rolling(20).mean()
    df["std"] = df["close"].rolling(20).std()
    df["z"] = (df["close"] - df["mean"]) / df["std"]
    df["atr"] = (df["high"] - df["low"]).rolling(14).mean()
    return df

def safe_order(side, size):
    try:
        return exchange.create_order(symbol, 'market', side, size)
    except Exception as e:
        msg = str(e)
        if "insufficient balance" in msg:
            print("⚠️ Balance issue — skipped")
        elif "minimum amount" in msg:
            print("⚠️ Size too small — skipped")
        else:
            print("Order error:", e)
        return None

# =========================
# MAIN LOOP

# =========================
while True:
    try:
        # 🔥 REAL BALANCE
        balance = exchange.fetch_balance()['total']['USDT']
        print(balance)
        df = indicators(fetch_candles())
        row = df.iloc[-1]

        ticker = exchange.fetch_ticker(symbol)
        price = ticker['last']

        if np.isnan(row["atr"]) or np.isnan(row["z"]):
            time.sleep(2)
            continue

        now = datetime.utcnow()
        cooldown_passed = not last_trade_time or (now - last_trade_time).seconds >= COOLDOWN*60

        # =========================
        # ENTRY
        # =========================
        if position is None and cooldown_passed:

            direction = None
            if row["z"] < -Z_ENTRY:
                direction = "long"
            elif row["z"] > Z_ENTRY:
                direction = "short"

            if direction:
                entry_price = price

                if direction == "long":
                    sl = entry_price - SL_ATR * row["atr"]
                    tp = entry_price + TP_ATR * row["atr"]
                else:
                    sl = entry_price + SL_ATR * row["atr"]
                    tp = entry_price - TP_ATR * row["atr"]

                stop_distance = abs(entry_price - sl)
                risk_amount = balance * risk_per_trade

                # 🔥 POSITION SIZE
                size = risk_amount / stop_distance

                # Buffer for fees/slippage
                max_affordable = (balance * 0.90) / entry_price
                size = min(size, max_affordable)

                # Precision fix
                size = round(size, precision)

                if size < min_amount:
                    print("⚠️ Too small size")
                    continue

                if size * entry_price > balance:
                    print("⚠️ Not enough balance")
                    continue

                side = "buy" if direction == "long" else "sell"
                order = safe_order(side, size)

                if order:
                    position = direction
                    position_size = size
                    last_trade_time = now

        # =========================
        # EXIT
        # =========================
        elif position:

            exit_trade = False

            if position == "long":
                if price <= sl or price >= tp:
                    exit_price = price
                    exit_trade = True

            elif position == "short":
                if price >= sl or price <= tp:
                    exit_price = price
                    exit_trade = True

            if exit_trade:
                side = "sell" if position == "long" else "buy"
                order = safe_order(side, position_size)

                if order:
                    pnl = (exit_price - entry_price) * position_size if position == "long" else (entry_price - exit_price) * position_size

                    fee = (entry_price + exit_price) * position_size * FEE
                    pnl -= fee

                    total_trades += 1
                    total_realized_pnl += pnl

                    log_trade({
                        "time": now,
                        "type": position,
                        "entry": entry_price,
                        "exit": exit_price,
                        "size": position_size,
                        "pnl": pnl,
                        "balance": balance
                    })

                    position = None

        # =========================
        # DASHBOARD
        # =========================
        clear()

        unrealized = 0
        if position == "long":
            unrealized = (price - entry_price) * position_size
        elif position == "short":
            unrealized = (entry_price - price) * position_size

        print("="*50)
        print(f"TIME: {now}")
        print("="*50)
        print(f"PRICE: {price:.2f}")
        print(f"BALANCE: {balance:.2f}")
        print("-"*50)
        print(f"POSITION: {position}")
        print(f"SIZE: {position_size:.6f}")
        print(f"ENTRY: {entry_price:.2f}")
        print(f"SL: {sl:.2f} | TP: {tp:.2f}")
        print(f"UNREALIZED: {unrealized:.2f}")
        print("-"*50)
        print(f"TRADES: {total_trades}")
        print(f"REALIZED PnL: {total_realized_pnl:.2f}")
        print("="*50)

        time.sleep(2)

    except Exception as e:
        print("Loop error:", e)
        time.sleep(2)