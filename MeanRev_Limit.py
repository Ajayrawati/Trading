import ccxt
import pandas as pd
import numpy as np
import time
from datetime import datetime, timedelta
import os

# =========================
# SETUP LOG FOLDER
# =========================
if not os.path.exists("Live_Log"):
    os.makedirs("Live_Log")

log_file = "Live_Log/log1.csv"

# =========================
# CLEAR TERMINAL
# =========================
def clear():
    os.system('cls' if os.name == 'nt' else 'clear')

# =========================
# LOG FUNCTION
# =========================
def log_trade(data):
    file_exists = os.path.isfile(log_file)
    pd.DataFrame([data]).to_csv(
        log_file,
        mode='a',
        header=not file_exists,
        index=False
    )

# =========================
# BINANCE TESTNET
# =========================
exchange = ccxt.binance({
    'apiKey': 'PpA9Lb3jOFlKIzF9taQfz3c8PM626r4RCoXzLJU1TVnVBIIZFm6TwuxyjBgqFMkJ',
    'secret': 'ie3y0VdVcJJ4JR0v4MZ9gWdwVwJdLISLVL8GlDgHVfxZkfTKfZJEzVFgGj9VZ3e8',
    'enableRateLimit': True
})
exchange.set_sandbox_mode(True)

symbol = 'BTC/USDT'
timeframe = '5m'

# =========================
# STRATEGY SETTINGS
# =========================
risk_per_trade = 0.015
Z_ENTRY = 2.0
SL_ATR = 0.4
TP_ATR = 1.6
FEE = 0.0004

balance = exchange.fetch_balance()['total']['BTC']

# =========================
# STATE
# =========================
position = None
entry_price = 0
sl = 0
tp = 0
position_size = 0
total_trades = 0
total_realized_pnl = 0

pending_order_id = None
pending_order_time = None
pending_direction = None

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

def place_limit(side, size, price):
    return exchange.create_order(symbol, 'limit', side, size, price)

def place_market(side, size):
    return exchange.create_order(symbol, 'market', side, size)

# =========================
# MAIN LOOP
# =========================
while True:
    balance = exchange.fetch_balance()['total']['USDT']

    try:
        df = indicators(fetch_candles())
        row = df.iloc[-1]

        ticker = exchange.fetch_ticker(symbol)
        curr = ticker['last']
        bid = ticker['bid']
        ask = ticker['ask']

        now = datetime.utcnow()

        # =========================
        # CHECK PENDING ORDER
        # =========================
        if pending_order_id:
            order = exchange.fetch_order(pending_order_id, symbol)

            if order['status'] == 'closed':
                position = pending_direction
                entry_price = order['average'] or order['price']
                pending_order_id = None
                print(f"{now} | FILLED {position} @ {entry_price}")

            elif now - pending_order_time > timedelta(minutes=5):
                exchange.cancel_order(pending_order_id, symbol)
                print(f"{now} | ORDER CANCELLED (timeout)")
                pending_order_id = None

        # =========================
        # ENTRY (LIMIT)
        # =========================
        if position is None and pending_order_id is None:
            direction = None

            if row["z"] < -Z_ENTRY:
                direction = "long"
            elif row["z"] > Z_ENTRY:
                direction = "short"

            if direction:
                if direction == "long":
                    entry = bid * 0.999
                    sl = entry - SL_ATR * row["atr"]
                    tp = entry + TP_ATR * row["atr"]
                else:
                    entry = ask * 1.001
                    sl = entry + SL_ATR * row["atr"]
                    tp = entry - TP_ATR * row["atr"]

                risk = balance * risk_per_trade
                size = risk / abs(entry - sl)
                size = min(size, balance / entry)

                side = 'buy' if direction == 'long' else 'sell'

                order = place_limit(side, size, entry)

                pending_order_id = order['id']
                pending_order_time = now
                pending_direction = direction
                position_size = size

        # =========================
        # EXIT (REAL-TIME)
        # =========================
        elif position:

            exit_trade = False

            if position == "long":
                if bid <= sl:
                    exit_price = bid
                    exit_trade = True
                elif bid >= tp:
                    exit_price = bid
                    exit_trade = True

            elif position == "short":
                if ask >= sl:
                    exit_price = ask
                    exit_trade = True
                elif ask <= tp:
                    exit_price = ask
                    exit_trade = True

            if exit_trade:
                side = 'sell' if position == 'long' else 'buy'
                place_market(side, position_size)

                if position == "long":
                    pnl = (exit_price - entry_price) * position_size
                else:
                    pnl = (entry_price - exit_price) * position_size

                fee = (entry_price + exit_price) * position_size * FEE
                pnl -= fee
                balance += pnl
                total_trades += 1
                total_realized_pnl += pnl

                # LOG TRADE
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
            unrealized = (bid - entry_price) * position_size
        elif position == "short":
            unrealized = (entry_price - ask) * position_size

        print("="*50)
        print(f"TIME: {now}")
        print("="*50)

        print(f"BALANCE: {curr:.2f} USDT")
        print(f"PRICE: BID {bid:.2f} | ASK {ask:.2f}")
        print(f"BALANCE: {balance:.2f} USDT")

        print("-"*50)

        print(f"POSITION: {position}")
        print(f"SIZE: {position_size:.6f}")
        print(f"ENTRY: {entry_price:.2f}")
        print(f"SL: {sl:.2f} | TP: {tp:.2f}")
        print(f"UNREALIZED PnL: {unrealized:.2f}")

        print("-"*50)
        print(f"TOTAL TRADES: {total_trades}")
        print(f"REALIZED PnL: {total_realized_pnl:.2f}")

        if pending_order_id:
            print(f"PENDING ORDER: {pending_direction}")
            print(f"ORDER TIME: {pending_order_time}")

        print("="*50)

        time.sleep(1)

    except Exception as e:
        print("Error:", e)
        time.sleep(1)