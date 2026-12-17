"""Selective demand-momentum bot for the pump.fun 6h paper replay.

Paper money only: 10 SOL of replay capital, ranked by net PnL after
fees, with a guardrail of a >=0.01 SOL round trip on at least 20
distinct mints and at most 50% drawdown.

Backtesting the first draft on the kit's dev dataset (four 6-hour
slices, an approximate local simulator: 2-slot latency, 125 bps curve
fees, constant-product fills) showed that chasing young coins early
and sizing at the order cap loses steadily: most pump.fun coins fade,
and fees plus slippage tax every round trip. What survived the sweep
was selectivity. This bot only buys a coin that many independent
buyers have already pushed to a real reserve depth and a price
multiple well above its create price, with buy-heavy recent flow and
no creator selling, and it stakes a fixed small amount so a fade
costs little while a runner still pays. One round trip per mint
spreads entries across coins for the guardrail, and a pace check
relaxes the bar in steps if round trips fall behind the elapsed
window, so a quiet window still reaches 20 mints.

Exits are mechanical and asymmetric: cut at -10%, take profit at
+50%, trail once up 30%, plus time, flow-reversal and
liquidity-drain exits. Deterministic throughout: no clock, no
network, no randomness, ties broken by mint address.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL


class Params:
    """Tuned entry/exit parameters (see module docstring for the sweep)."""

    # Entry bar, normal regime.
    max_age_slots = 2_500        # ~17 minutes at 0.4s slots
    min_trades = 25
    min_buyers = 15
    min_real_quote = 12 * SOL    # deep enough that the cap allows the stake
    min_multiple = 1.2           # price vs create price
    max_multiple = 2.2
    flow_window = 300            # slots of recent flow
    min_flow_net = 3 * SOL // 10
    min_buy_share = 0.65
    max_creator_sell = SOL // 20

    # Fixed small stake: a fade is cheap, a +50% runner still pays.
    stake = SOL // 20            # 0.05 SOL, safely over the 0.01 bar

    # Exits.
    take_profit = 1.50
    trail_arm = 1.30
    trail_drop = 0.85
    stop_loss = 0.90
    max_hold_slots = 4_500       # ~30 minutes
    flow_exit_net = -SOL // 2
    liquidity_floor = 0.40

    buy_slippage_bps = 3_000
    sell_slippage_bps = 3_000

    # Pace: 28 distinct round trips targeted by 35k elapsed slots.
    pace_target = 28
    pace_horizon = 35_000


class Tape:
    """Per-mint summary of the trade tape seen so far."""

    __slots__ = ("created_slot", "creator", "create_price", "trades",
                 "buyers", "creator_sell", "flow", "last_trade_slot")

    def __init__(self, slot, creator, price):
        self.created_slot = slot
        self.creator = creator
        self.create_price = price
        self.trades = 0
        self.buyers = set()
        self.creator_sell = 0
        self.flow = deque()  # (slot, signed lamports)
        self.last_trade_slot = slot

    def note_trade(self, event):
        amount = int(event["quote_amount"])
        self.trades += 1
        self.last_trade_slot = event["slot"]
        if event["is_buy"]:
            self.buyers.add(event["user"])
            self.flow.append((event["slot"], amount))
        else:
            self.flow.append((event["slot"], -amount))
            if event["user"] == self.creator:
                self.creator_sell += amount

    def recent_flow(self, slot, window):
        """(net, gross) signed lamports inside the window ending at slot."""
        cutoff = slot - window
        while self.flow and self.flow[0][0] < cutoff:
            self.flow.popleft()
        net = gross = 0
        for _, signed in self.flow:
            net += signed
            gross += signed if signed > 0 else -signed
        return net, gross


class Holding:
    """Bot-side bookkeeping for one open or buy-pending position."""

    __slots__ = ("entry_slot", "entry_price", "peak_price", "entry_real", "selling")

    def __init__(self, slot, price, real_quote):
        self.entry_slot = slot
        self.entry_price = price
        self.peak_price = price
        self.entry_real = real_quote
        self.selling = False


def spot(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


class Bot:
    def __init__(self, params=Params):
        self.p = params
        self.tapes = {}       # mint -> Tape, insertion ordered
        self.holdings = {}    # mint -> Holding
        self.traded = set()   # one round trip per mint
        self.first_slot = None
        self.round_trips = 0

    # -- tape ---------------------------------------------------------

    def observe(self, batch):
        touched = []
        for e in batch["events"]:
            mint = e["mint"]
            if e["event"] == "CreateEvent":
                vt = int(e["virtual_token_reserves"])
                vq = int(e["virtual_quote_reserves"])
                self.tapes[mint] = Tape(e["slot"], e.get("creator"),
                                        vq / vt if vt > 0 else 0.0)
                touched.append(mint)
            elif e["event"] == "TradeEvent":
                tape = self.tapes.get(mint)
                if tape is not None:
                    tape.note_trade(e)
                    touched.append(mint)
        return touched

    def reconcile_fills(self, state, batch):
        for f in batch["fills"]:
            mint = f["mint"]
            if f["status"] != "filled":
                if f["side"] == "buy":
                    self.holdings.pop(mint, None)
                    self.traded.discard(mint)
                elif mint in self.holdings:
                    self.holdings[mint].selling = False
                continue
            if f["side"] == "sell":
                if self.holdings.pop(mint, None) is not None:
                    self.round_trips += 1
            else:
                held = state.positions.get(mint)
                curve = state.curves.get(mint)
                if held is not None and held.token_amount > 0:
                    self.holdings[mint] = Holding(
                        batch["slot"],
                        held.cost_lamports / held.token_amount,
                        curve.real_quote_reserves if curve else 0,
                    )

    # -- entry --------------------------------------------------------

    def relaxation(self, slot):
        """0 = normal bar; higher = further behind the round-trip pace."""
        if self.first_slot is None:
            return 0
        elapsed = min(slot - self.first_slot, self.p.pace_horizon)
        expected = self.p.pace_target * elapsed / self.p.pace_horizon
        behind = expected - (self.round_trips + len(self.holdings))
        if behind <= 2:
            return 0
        return 1 if behind <= 6 else 2

    def entry_score(self, state, mint, slot, relax):
        """Score if mint passes the (possibly relaxed) entry bar."""
        p = self.p
        tape = self.tapes.get(mint)
        curve = state.curves.get(mint)
        if tape is None or curve is None or curve.complete:
            return None
        if mint in self.traded or mint in self.holdings:
            return None
        age = slot - tape.created_slot
        if age < 0 or age > p.max_age_slots + relax * 2_000:
            return None
        if tape.trades < p.min_trades - relax * 6:
            return None
        if len(tape.buyers) < p.min_buyers - relax * 3:
            return None
        if curve.real_quote_reserves < p.min_real_quote // (relax + 1):
            return None
        if tape.creator_sell > p.max_creator_sell:
            return None
        price = spot(curve)
        if price <= 0 or tape.create_price <= 0:
            return None
        multiple = price / tape.create_price
        if multiple < p.min_multiple - relax * 0.1:
            return None
        if multiple > p.max_multiple + relax * 0.8:
            return None
        net, gross = tape.recent_flow(slot, p.flow_window)
        if gross <= 0 or net < p.min_flow_net // (relax + 1):
            return None
        if (gross + net) / (2 * gross) < p.min_buy_share - relax * 0.08:
            return None
        if state.max_buy_lamports(mint) < p.stake:
            return None
        return net / SOL + (multiple - 1.0) + len(tape.buyers) / 20.0 - age / 10_000.0

    # -- exit ---------------------------------------------------------

    def should_exit(self, state, mint, holding, slot):
        p = self.p
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            return False  # the harness closes completed curves itself
        price = spot(curve)
        if price <= 0 or holding.entry_price <= 0:
            return False
        holding.peak_price = max(holding.peak_price, price)
        ratio = price / holding.entry_price
        if ratio >= p.take_profit or ratio <= p.stop_loss:
            return True
        if (holding.peak_price / holding.entry_price >= p.trail_arm
                and price <= holding.peak_price * p.trail_drop):
            return True
        if slot - holding.entry_slot >= p.max_hold_slots:
            return True
        if (holding.entry_real > 0
                and curve.real_quote_reserves < holding.entry_real * p.liquidity_floor):
            return True
        tape = self.tapes.get(mint)
        if tape is not None and ratio < 1.0:
            net, _ = tape.recent_flow(slot, p.flow_window)
            if net <= p.flow_exit_net:
                return True
        return False

    # -- main loop ------------------------------------------------------

    def on_batch(self, state, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        touched = self.observe(batch)
        self.reconcile_fills(state, batch)

        caps = state.hello["caps"]
        order_cap = caps["max_orders_per_batch"]
        orders = []

        # Exits first: freeing a slot matters more than a new entry.
        for mint in list(self.holdings):
            if len(orders) >= order_cap:
                break
            holding = self.holdings[mint]
            held = state.positions.get(mint)
            if held is None or holding.selling:
                continue
            if not self.should_exit(state, mint, holding, slot):
                continue
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": held.token_amount,
                "max_slippage_bps": self.p.sell_slippage_bps,
            })
            holding.selling = True

        # Entries: best-scoring touched mints that fit the caps and cash.
        slots_free = caps["max_open_positions"] - state.committed_position_count()
        free_cash = state.free_cash_lamports()
        tx = state.tx_fee_lamports()
        if slots_free > 0 and len(orders) < order_cap:
            relax = self.relaxation(slot)
            scored = []
            for mint in dict.fromkeys(touched):
                score = self.entry_score(state, mint, slot, relax)
                if score is not None:
                    scored.append((score, mint))
            scored.sort(key=lambda c: (-c[0], c[1]))
            for _, mint in scored:
                if slots_free <= 0 or len(orders) >= order_cap:
                    break
                if free_cash < self.p.stake + tx:
                    continue
                orders.append({
                    "side": "buy",
                    "mint": mint,
                    "quote_lamports": self.p.stake,
                    "max_slippage_bps": self.p.buy_slippage_bps,
                })
                curve = state.curves[mint]
                self.holdings[mint] = Holding(slot, spot(curve),
                                              curve.real_quote_reserves)
                self.traded.add(mint)
                free_cash -= self.p.stake + tx
                slots_free -= 1

        # Prune stale tapes so a long window stays light.
        if slot % 5_000 == 0:
            stale = [m for m, t in self.tapes.items()
                     if m not in self.holdings and slot - t.last_trade_slot > 12_000]
            for m in stale:
                del self.tapes[m]

        return orders


bot = Bot()

if __name__ == "__main__":
    makefun_bot.run(bot.on_batch)
