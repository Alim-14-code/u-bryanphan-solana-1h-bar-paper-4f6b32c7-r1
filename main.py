"""Deterministic Solana 1H capitulation-dip trading bot."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars


# Module state
closes_history: dict = {}
entry_info: dict = {}
total_orders: int = 0
last_buy_seq: int | None = None
last_processed_seq: int = -1


def rsi(closes: list, period: int) -> float | None:
    """Compute RSI over closes list with given period."""
    if period < 2 or len(closes) < period + 1:
        return None
    changes = [closes[i] - closes[i - 1] for i in range(-period, 0)]
    gains = [c for c in changes if c > 0]
    losses = [-c for c in changes if c < 0]
    avg_gain = sum(gains) / period if gains else 0.0
    avg_loss = sum(losses) / period if losses else 0.0
    if avg_loss == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def ret(closes: list, k: int) -> float | None:
    """Compute k-bar return: closes[-1] / closes[-k-1] - 1."""
    if len(closes) < k + 2:
        return None
    return closes[-1] / closes[-k - 1] - 1.0


def ema(closes: list, period: int = 12) -> float | None:
    """Compute EMA with given period."""
    if len(closes) < period:
        return None
    alpha = 2.0 / (period + 1)
    sma = sum(closes[:period]) / period
    ema_val = sma
    for price in closes[period:]:
        ema_val = price * alpha + ema_val * (1.0 - alpha)
    return ema_val


def on_batch(state, batch) -> list:
    """Process a batch and return orders."""
    global closes_history, entry_info, total_orders, last_buy_seq, last_processed_seq

    # 1. Update closes history
    if state.seq > last_processed_seq:
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym not in closes_history:
                closes_history[sym] = []
            raw_close = float(bar["c"])
        if raw_close > 0:
            closes_history[sym].append(raw_close)
        last_processed_seq = state.seq

    # 2. Compute indicators per symbol
    indicators = {}
    for sym in state.latest:
        hist = closes_history.get(sym, [])
        if len(hist) >= 15:
            period = 14
        elif len(hist) >= 8:
            period = len(hist) - 1
        else:
            period = -1

        rsi_val = rsi(hist, period) if period >= 2 else None
        ret6 = ret(hist, 6)
        ret24 = ret(hist, 24)
        indicators[sym] = {"rsi": rsi_val, "ret6": ret6, "ret24": ret24}

    # 3. EXITS first
    sells = []
    exit_syms = []
    for sym, holding in list(state.positions.items()):
        if sym not in entry_info:
            continue

        info = entry_info[sym]
        entry_seq = info["entry_seq"]
        entry_close = info["entry_close"]
        kind = info["kind"]

        if sym not in state.latest:
            continue
        latest_close = float(state.latest[sym]["c"])
        if latest_close <= 0:
            continue
        pnl = latest_close / entry_close - 1.0
        age = state.seq - entry_seq

        should_exit = False

        if kind == "dip":
            should_exit = (
                age >= 7
                or pnl >= 0.04
                or pnl <= -0.05
                or (indicators[sym]["rsi"] is not None and indicators[sym]["rsi"] > 62)
            )
        elif kind == "mom":
            should_exit = (
                age >= 13
                or pnl >= 0.08
                or pnl <= -0.04
                or (indicators[sym]["rsi"] is not None and indicators[sym]["rsi"] > 78)
                or (indicators[sym]["ret6"] is not None and indicators[sym]["ret6"] < -0.02)
            )

        if should_exit:
            if holding.qty <= 0:
            continue
        sells.append({"side": "sell", "symbol": sym, "qty": holding.qty, "max_slippage_bps": 150})
            exit_syms.append(sym)

    if sells:
        for sym in exit_syms:
            if sym in entry_info:
                del entry_info[sym]
        total_orders += len(sells)
        return sells

    # 4. DIP ENTRIES
    remaining_cash = int(state.cash * 0.98)
    buys = []

    # Candidates: not in positions, rsi not None and <=35, ret6 not None and <=-0.01, not (ret24 not None and >0)
    candidates = []
    for sym in state.latest:
        if sym in state.positions:
            continue
        ind = indicators[sym]
        if ind["rsi"] is None:
            continue
        if ind["rsi"] > 35:
            continue
        if ind["ret6"] is None:
            continue
        if ind["ret6"] > -0.01:
            continue
        if ind["ret24"] is not None and ind["ret24"] > 0.0:
            continue

        score = ind["rsi"] + ind["ret6"] * 200
        candidates.append((score, sym))

    # Sort ascending by (score, symbol) - weakest first
    candidates.sort(key=lambda x: (x[0], x[1]))

    for score, sym in candidates:
        if len(state.positions) + len(buys) >= 4:
            break

        notional = min(state.weight_room(sym), state.equity // 4, remaining_cash)
        if notional < 2000000:
            continue

        buys.append({"side": "buy", "symbol": sym, "notional_quote_units": notional, "max_slippage_bps": 150})
        entry_info[sym] = {"entry_seq": state.seq, "entry_close": float(state.latest[sym]["c"]), "kind": "dip"}
        remaining_cash -= notional
        last_buy_seq = state.seq

    if buys:
        total_orders += len(buys)
        return buys

    # 5. MOMENTUM FALLBACK (only if no positions)
    if not state.positions:
        warmup_done_seq = state.seq - state.warmup_bars
        can_mom = warmup_done_seq >= 18 and (last_buy_seq is None or state.seq - last_buy_seq >= 18)

        if can_mom:
            mom_candidates = []
            for sym in state.latest:
                hist = closes_history.get(sym, [])
                if sym not in state.latest:
                    continue
                latest_close = float(state.latest[sym]["c"])
                ret12 = ret(hist, 12)
                ema12 = ema(hist, 12)
                rsi_val = indicators[sym]["rsi"]

                if ret12 is None or ret12 <= 0.02:
                    continue
                if ema12 is None or latest_close <= ema12:
                    continue
                if rsi_val is None or not (50 <= rsi_val <= 72):
                    continue

                mom_candidates.append((ret12, sym))

            # Sort by ret12 descending, tie-break symbol ascending
            mom_candidates.sort(key=lambda x: (-x[0], x[1]))

            for ret12_val, sym in mom_candidates:
                if len(state.positions) + len(buys) >= 2:
                    break

                notional = min(state.weight_room(sym), state.equity // 2, remaining_cash)
                if notional < 2000000:
                    continue

                buys.append({"side": "buy", "symbol": sym, "notional_quote_units": notional, "max_slippage_bps": 150})
                entry_info[sym] = {"entry_seq": state.seq, "entry_close": float(state.latest[sym]["c"]), "kind": "mom"}
                remaining_cash -= notional
                last_buy_seq = state.seq

            if buys:
                total_orders += len(buys)
                return buys

    # 6. Else return []
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
