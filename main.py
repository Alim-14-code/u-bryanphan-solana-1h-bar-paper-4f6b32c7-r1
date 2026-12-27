import sys, os

# Insert vendor directory relative to this file
vendor_dir = os.path.join(os.path.dirname(__file__), 'vendor')
if vendor_dir not in sys.path:
    sys.path.insert(0, vendor_dir)

import makefun_bars
from decimal import Decimal

# Global state for the bot (persisted across batches)
_closes_hist = {}          # symbol -> list of close prices (float)
_entry_info = {}          # symbol -> {'entry_seq': int, 'entry_close': float, 'kind': str}
_total_orders = 0         # total orders issued so far
_last_buy_seq = None      # seq of last buy order (int)
_last_processed_seq = -1  # last state.seq we processed for history

def _rsi(closes, period):
    """Calculate RSI over the given period. Returns float or None."""
    if period < 2 or len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(-period, 0):
        change = closes[i] - closes[i - 1]
        if change > 0:
            gains.append(change)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(-change)
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def _ret(closes, k):
    """Return simple return over k bars: (latest/close[-k-1]) - 1 or None."""
    if len(closes) < k + 2:
        return None
    return closes[-1] / closes[-k-1] - 1

def _ema(closes, period=12):
    """Calculate EMA for the most recent bar given full close history."""
    if len(closes) < period:
        return None
    alpha = 2 / (period + 1)
    ema = sum(closes[:period]) / period  # simple SMA as seed
    for price in closes[period:]:
        ema = price * alpha + ema * (1 - alpha)
    return ema

def on_batch(state, batch):
    global _closes_hist, _entry_info, _total_orders, _last_buy_seq, _last_processed_seq

    # ------------------------------------------------------------
    # 1. Record bar history (once per state.seq)
    # ------------------------------------------------------------
    if state.seq <= _last_processed_seq:
        # duplicate call, ignore history update
        pass
    else:
        for bar in batch.get('bars', []):
            sym = bar['symbol']
            close = float(bar['c'])
            _closes_hist.setdefault(sym, []).append(close)
        _last_processed_seq = state.seq

    # ------------------------------------------------------------
    # Helper: compute RSI and returns per symbol
    # ------------------------------------------------------------
    rsi = {}
    ret6 = {}
    ret24 = {}
    for sym, hist in _closes_hist.items():
        # RSI period logic
        if len(hist) >= 15:
            period = 14
        elif len(hist) >= 8:
            period = len(hist) - 1
        else:
            period = None
        if period:
            rsi[sym] = _rsi(hist, period)
        else:
            rsi[sym] = None
        ret6[sym] = _ret(hist, 6)
        ret24[sym] = _ret(hist, 24)

    # ------------------------------------------------------------
    # 2. Exits (must be processed before any entries)
    # ------------------------------------------------------------
    sells = []
    for sym, holding in state.positions.items():
        if sym not in _entry_info:
            continue  # safety
        info = _entry_info[sym]
        latest_close = float(state.latest[sym]['c'])
        pnl = latest_close / info['entry_close'] - 1
        age = state.seq - info['entry_seq']
        # Determine which rule set applies (dip or mom)
        kind = info['kind']
        exit_trigger = False
        if kind == 'dip':
            if age >= 7 or pnl >= 0.04 or pnl <= -0.05:
                exit_trigger = True
            elif rsi.get(sym) is not None and rsi[sym] > 62:
                exit_trigger = True
        else:  # momentum
            if age >= 13 or pnl >= 0.08 or pnl <= -0.04:
                exit_trigger = True
            elif rsi.get(sym) is not None and rsi[sym] > 78:
                exit_trigger = True
            elif ret6.get(sym) is not None and ret6[sym] < -0.02:
                exit_trigger = True
        if exit_trigger:
            sells.append({
                "side": "sell",
                "symbol": sym,
                "qty": holding['qty'],
                "max_slippage_bps": 150,
            })
    if sells:
        # Clean entry info for sold symbols
        for o in sells:
            _entry_info.pop(o['symbol'], None)
        _total_orders += len(sells)
        return sells

    # ------------------------------------------------------------
    # 3. Dip entries (only if no sells this batch)
    # ------------------------------------------------------------
    buys = []
    # Determine cash budget constraints
    cash_budget = int(state.cash * 0.98)  # 98% of cash available for this batch
    remaining_cash = cash_budget

    # Identify dip candidates
    dip_candidates = []
    for sym in state.latest.keys():
        if sym in state.positions:
            continue
        if rsi.get(sym) is None or rsi[sym] > 35:
            continue
        if ret6.get(sym) is None or ret6[sym] > -0.01:
            continue
        if ret24.get(sym) is not None and ret24[sym] > 0.0:
            continue
        # Score: lower is better (we want weakest)
        score = (rsi[sym] or 0) + (ret6[sym] or 0) * 200
        dip_candidates.append((score, sym))
    dip_candidates.sort(key=lambda x: (x[0], x[1]))

    for _, sym in dip_candidates:
        if len(state.positions) + len(buys) >= 4:
            break
        # Determine notional size
        weight_room = state.weight_room(sym)
        equity_share = state.equity // 4
        notional = min(weight_room, equity_share, remaining_cash)
        if notional < 2_000_000:
            continue
        buys.append({
            "side": "buy",
            "symbol": sym,
            "notional_quote_units": int(notional),
            "max_slippage_bps": 150,
        })
        # Record entry info
        _entry_info[sym] = {
            "entry_seq": state.seq,
            "entry_close": float(state.latest[sym]['c']),
            "kind": "dip",
        }
        remaining_cash -= notional
        _last_buy_seq = state.seq

    if buys:
        _total_orders += len(buys)
        return buys

    # ------------------------------------------------------------
    # 4. Momentum fallback (only when no positions held)
    # ------------------------------------------------------------
    if not state.positions:
        # Ensure enough bars elapsed since warmup
        bars_elapsed = state.seq - state.warmup_bars
        if bars_elapsed >= 18:
            # Ensure at least 18 bars since last buy
            if _last_buy_seq is None or (state.seq - _last_buy_seq) >= 18:
                # Compute ret(12) and EMA12 per symbol
                mom_candidates = []
                for sym, hist in _closes_hist.items():
                    r12 = _ret(hist, 12)
                    if r12 is None:
                        continue
                    ema12 = _ema(hist, 12)
                    latest_close = float(state.latest[sym]['c'])
                    if ema12 is None or latest_close <= ema12:
                        continue
                    if rsi.get(sym) is None or not (50 <= rsi[sym] <= 72):
                        continue
                    if r12 <= 0.02:
                        continue
                    mom_candidates.append((r12, sym))
                if mom_candidates:
                    mom_candidates.sort(key=lambda x: -x[0])  # strongest first
                    for r12, sym in mom_candidates[:2]:
                        if len(state.positions) + len(buys) >= 2:
                            break
                        weight_room = state.weight_room(sym)
                        equity_share = state.equity // 2
                        notional = min(weight_room, equity_share, remaining_cash)
                        if notional < 2_000_000:
                            continue
                        buys.append({
                            "side": "buy",
                            "symbol": sym,
                            "notional_quote_units": int(notional),
                            "max_slippage_bps": 150,
                        })
                        _entry_info[sym] = {
                            "entry_seq": state.seq,
                            "entry_close": latest_close,
                            "kind": "mom",
                        }
                        remaining_cash -= notional
                        _last_buy_seq = state.seq
    if buys:
        _total_orders += len(buys)
        return buys

    # ------------------------------------------------------------
    # 5. Default: hold cash
    # ------------------------------------------------------------
    return []

if __name__ == "__main__":
    makefun_bars.run(on_batch)
