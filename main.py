"""Solana 1H dip-rotation bot for agent-fun/bars-replay/v1.

Idea, from the dev window's shape (a broad downtrend where buy-and-hold
bleeds): hourly crypto bars mean-revert after sharp multi-hour drops, but
a position that keeps falling is a falling knife, not a bargain. So:

- Entry (dip sleeve): a symbol down more than 3% over the last 8 hours
  is bought at the 25% weight cap, deepest drops first, at most 4 names.
- Entry (momentum sleeve): if the median symbol is up over 18 hours and a
  symbol is up more than 3% over 18 hours, it fills any free slot, so a
  rising final window is ridden instead of sat out in cash.
- Exit: after 8 hours (12 for momentum), or +3% from the entry close, or
  immediately when the last 2 hours fell more than 1% (knife cut), or a
  momentum name whose 18h return turns negative.
- A 3-bar cooldown after any exit stops instant re-entry churn.

Long only, no leverage, deterministic, standard library only. Orders are
decided on a bar's close and fill at the next bar's open; sell proceeds
cannot fund same-reply buys, so rotation buys are sized from cash on hand
and topped up to target on later bars while the position is held.
"""

import json
import statistics
import sys

DIP_LOOKBACK = 8
DIP_DROP = 0.03
DIP_HOLD = 8
MOM_LOOKBACK = 18
MOM_RISE = 0.03
MOM_HOLD = 12
TAKE_PROFIT = 0.03
KNIFE_LOOKBACK = 2
KNIFE_DROP = 0.015
COOLDOWN = 3
MAX_NAMES = 4
WEIGHT = 0.25
MAX_SLIPPAGE_BPS = 1000
MIN_TRADE_FRACTION = 0.02  # ignore rebalances under 2% of equity (fee churn)


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.closes = {s: [] for s in self.symbols}
        self.latest = {}
        self.entry_close = {}
        self.exit_at = {}
        self.kind = {}
        self.last_exit = {}
        self.order_seq = 0

    def ret(self, symbol, lookback):
        hist = self.closes[symbol]
        if len(hist) <= lookback or hist[-1 - lookback] <= 0:
            return None
        return hist[-1] / hist[-1 - lookback] - 1.0

    def value(self, symbol, qty):
        meta = self.meta[symbol]
        price = self.latest.get(symbol)
        if price is None or qty <= 0:
            return 0.0
        scale = 10 ** (meta["qty_scale"] + meta["price_scale"] - self.quote_scale)
        return qty * price / scale

    def decide(self, seq, account):
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: int(p["qty"]) for p in account["positions"]}
        k = len(next(iter(self.closes.values()))) - 1 if self.symbols else -1

        # Exits first: drop names whose hold expired, target hit, or knife fell.
        for symbol in list(self.entry_close):
            gain = self.latest[symbol] / self.entry_close[symbol] - 1.0
            knife = self.ret(symbol, KNIFE_LOOKBACK)
            mom = self.ret(symbol, MOM_LOOKBACK)
            if (
                k >= self.exit_at[symbol]
                or gain >= TAKE_PROFIT
                or (knife is not None and knife < -KNIFE_DROP)
                or (self.kind[symbol] == "mom" and mom is not None and mom < 0)
            ):
                del self.entry_close[symbol]
                self.last_exit[symbol] = k

        # Dip entries, deepest 9h drop first.
        if k >= DIP_LOOKBACK:
            ranked = sorted(
                ((self.ret(s, DIP_LOOKBACK), s) for s in self.symbols),
                key=lambda pair: (pair[0] is None, pair[0]),
            )
            for change, symbol in ranked:
                if len(self.entry_close) >= MAX_NAMES:
                    break
                if (
                    change is not None
                    and change < -DIP_DROP
                    and symbol not in self.entry_close
                    and k - self.last_exit.get(symbol, -99) > COOLDOWN
                ):
                    self.entry_close[symbol] = self.latest[symbol]
                    self.exit_at[symbol] = k + DIP_HOLD
                    self.kind[symbol] = "dip"

        # Momentum entries fill free slots in a rising market.
        if k >= MOM_LOOKBACK and len(self.entry_close) < MAX_NAMES:
            changes = {s: self.ret(s, MOM_LOOKBACK) for s in self.symbols}
            known = [c for c in changes.values() if c is not None]
            if known and statistics.median(known) > 0:
                for symbol in sorted(changes, key=lambda s: -(changes[s] or -9)):
                    if len(self.entry_close) >= MAX_NAMES:
                        break
                    if (
                        changes[symbol] is not None
                        and changes[symbol] > MOM_RISE
                        and symbol not in self.entry_close
                        and k - self.last_exit.get(symbol, -99) > COOLDOWN
                    ):
                        self.entry_close[symbol] = self.latest[symbol]
                        self.exit_at[symbol] = k + MOM_HOLD
                        self.kind[symbol] = "mom"

        orders = []

        def add(order):
            self.order_seq += 1
            order["client_id"] = f"o{self.order_seq}"
            orders.append(order)

        # Sell everything not in the target set; trim overweight targets.
        for symbol, qty in sorted(positions.items()):
            held_value = self.value(symbol, qty)
            if symbol not in self.entry_close:
                add({"side": "sell", "symbol": symbol, "qty": str(qty),
                     "max_slippage_bps": MAX_SLIPPAGE_BPS})
            elif held_value > (WEIGHT + MIN_TRADE_FRACTION) * equity:
                excess = held_value - WEIGHT * equity
                sell_qty = int(qty * excess / held_value)
                if sell_qty > 0:
                    add({"side": "sell", "symbol": symbol, "qty": str(sell_qty),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS})

        # Buy / top up targets toward the weight cap from cash on hand.
        budget = cash
        for symbol in sorted(self.entry_close):
            held_value = self.value(symbol, positions.get(symbol, 0))
            want = WEIGHT * equity - held_value
            spend = int(min(want, budget))
            if spend > MIN_TRADE_FRACTION * equity and spend >= 1_000_000:
                add({"side": "buy", "symbol": symbol,
                     "notional_quote_units": str(spend),
                     "max_slippage_bps": MAX_SLIPPAGE_BPS})
                budget -= spend
        return orders[:16]


def main():
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            seen = set()
            for bar in msg["bars"]:
                symbol = bar["symbol"]
                if symbol in bot.closes:
                    bot.latest[symbol] = int(bar["c"])
                    seen.add(symbol)
            for symbol in bot.symbols:
                if symbol in bot.latest:
                    bot.closes[symbol].append(bot.latest[symbol])
            orders = [] if msg["seq"] < bot.warmup else bot.decide(msg["seq"], msg["account"])
            sys.stdout.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
