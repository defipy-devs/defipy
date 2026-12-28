"""Swap and price-move results against the on-chain contract math.

The reference is _onchain_reference: integer ports of the contracts, with no
use of the library under test. Pools are built through StateTwinBuilder and
their raw state is read back, so any difference is in the math being tested.

Tolerances, and why each is what it is
--------------------------------------
Swap output, V2 / V3 / Stableswap: REL_FLOAT = 1e-15 relative. The contract
    result is exact; the library returns a double, which holds ~16 digits.
Pool state after a V3 or Stableswap swap: 0 wei. Both are kept as integers.
Pool state after a V2 swap: REL_FLOAT of the amount out, as the library sends
    the output through a double before updating the integer reserve.
Swap output, Balancer: 3e-14 of the output balance. The contract adds up to
    1e-14 to the power (MAX_POW_RELATIVE_ERROR) in the pool's favour, on top
    of a 1e-14 error in the power itself; the library rounds neither way.
Price moves: REL_MOVE = 1e-12 relative on value, ABS_IL = 1e-12 on IL.
    These are float formulas compared with integer balances.
Price impact: ABS_IMPACT = 1e-15 absolute, as it is a fraction of 1.
"""

from decimal import Decimal, getcontext
from fractions import Fraction
from math import isqrt

import pytest

from defipy.primitives.execution import CalculateSlippage, DetectMEV
from defipy.primitives.position import (
    SimulateBalancerPriceMove, SimulatePriceMove, SimulateStableswapPriceMove,
)
from defipy.primitives.risk import AssessDepegRisk
from defipy.process.swap import Swap
from defipy.twin import (
    BalancerPoolSnapshot, StableswapPoolSnapshot, StateTwinBuilder,
    V2PoolSnapshot, V3PoolSnapshot,
)

from . import _onchain_reference as ref

REL_FLOAT = 1e-15
REL_MOVE = 1e-12
ABS_IL = 1e-12
ABS_IMPACT = 1e-15
BALANCER_POW_ERROR = 3e-14

WEI = 10 ** 18
# Fractions of the input reserve
SIZES = [Fraction(1, 10 ** 6), Fraction(1, 1000), Fraction(1, 100),
         Fraction(1, 4)]
MOVES = [Fraction(-1, 2), Fraction(-1, 10), Fraction(-1, 1000),
         Fraction(1, 1000), Fraction(1, 10), Fraction(1, 2)]
SHARE = Fraction(1, 10)


def wei(amount):
    """The 18-decimal integer a float stands for, by its shortest repr."""
    return int(Decimal(str(amount)) * WEI)


def assert_rel(got, want_wei, rel):
    want = Fraction(want_wei) / WEI
    err = abs(Fraction(float(got)) - want) / abs(want)
    assert err <= rel, "got {!r}, want {!r}, relative error {:.3e}".format(
        float(got), float(want), float(err))


def uni_tokens(lp):
    tokens = lp.factory.token_from_exchange[lp.name]
    return tokens[lp.token0], tokens[lp.token1]


def vault_tokens(lp):
    return [lp.vault.get_token(n) for n in lp.tkn_reserves]


def build_v2():
    return StateTwinBuilder().build(V2PoolSnapshot(
        pool_id="v2", token0_name="ETH", token1_name="DAI",
        reserve0=1234.5, reserve1=2345678.75))


def build_v3(fee=3000, spacing=60, **ticks):
    return StateTwinBuilder().build(V3PoolSnapshot(
        pool_id="v3", token0_name="ETH", token1_name="DAI",
        reserve0=1234.5, reserve1=2345678.75, fee=fee,
        tick_spacing=spacing, **ticks))


def build_balancer(w0, fee=None):
    return StateTwinBuilder().build(BalancerPoolSnapshot(
        pool_id="bal", token0_name="ETH", token1_name="DAI",
        reserve0=1234.5, reserve1=2345678.75,
        weight0=w0, weight1=round(1 - w0, 2), fee=fee))


def build_stableswap(amp, reserves=(1000000.0, 1000000.0), fee=None):
    return StateTwinBuilder().build(StableswapPoolSnapshot(
        pool_id="ss", token_names=["USDC", "DAI"],
        reserves=list(reserves), A=amp, fee=fee))


# ─── The reference itself ───────────────────────────────────────────────────

def test_reference_v2_is_the_largest_output_the_pair_accepts():
    """UniswapV2Pair.swap requires the fee-adjusted k not to fall."""
    amount, r_in, r_out = 10 ** 18, 10 ** 22, 5 * 10 ** 21
    out = ref.v2_amount_out(amount, r_in, r_out)

    def accepted(o):
        adjusted = (r_in + amount) * 1000 - amount * 3
        return adjusted * (r_out - o) * 1000 >= r_in * r_out * 1000 ** 2

    assert accepted(out) and not accepted(out + 1)


@pytest.mark.parametrize(
    "tick", [-887272, -75500, -61, -1, 0, 1, 60, 46054, 75500, 887272])
def test_reference_tick_math(tick):
    getcontext().prec = 60
    exact = Decimal("1.0001") ** (Decimal(tick) / 2) * 2 ** 96
    got = ref.v3_sqrt_ratio_at_tick(tick)
    # The contract rounds up to one unit; at the top of the range its
    # 128-bit reciprocal is itself only good to ~3e-20.
    assert abs(got - exact) <= 1 + exact * Decimal("1e-19")
    if tick == -887272:
        assert got == 4295128739                     # MIN_SQRT_RATIO
    if tick == 887272:
        # MAX_SQRT_RATIO
        assert got == 1461446703485210103287273052203988822378723970342


@pytest.mark.parametrize("x", ["0.2", "0.77", "0.91", "0.9999", "1.05", "3"])
@pytest.mark.parametrize("y", ["0.25", "0.5", "1.5", "4"])
def test_reference_balancer_pow(x, y):
    getcontext().prec = 60
    exact = Decimal(x) ** Decimal(y) * WEI
    got = ref.balancer_pow(int(Decimal(x) * WEI), int(Decimal(y) * WEI))
    assert abs(got - exact) <= exact * Decimal("1e-14") + 1


@pytest.mark.parametrize("amp", [10, 100, 2000])
def test_reference_curve_price_is_the_marginal_swap(amp):
    xp = [1300000 * WEI, 700000 * WEI]
    dx = 10 ** 9 * 10 ** 6
    dy = xp[1] - ref.curve_y(0, 1, xp[0] + dx, xp, amp)
    assert dy / dx == pytest.approx(ref.curve_price(xp, amp) / 1e36, rel=1e-8)


# ─── Swaps ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
def test_v2_swap(side, size):
    lp = build_v2()
    reserves = [int(lp.reserve0), int(lp.reserve1)]
    amount = float(reserves[side] * size / WEI)
    want = ref.v2_amount_out(wei(amount), reserves[side], reserves[1 - side])

    token = uni_tokens(lp)[side]
    assert_rel(DetectMEV().apply(lp, token, amount, 0.0).theoretical_output,
               want, REL_FLOAT)
    slip = CalculateSlippage().apply(lp, token, amount)
    assert_rel(slip.execution_price * amount, want, 2 * REL_FLOAT)

    assert_rel(Swap().apply(lp, token, "u", amount), want, REL_FLOAT)
    after = [int(lp.reserve0), int(lp.reserve1)]
    assert after[side] == reserves[side] + wei(amount)
    moved = reserves[1 - side] - after[1 - side]
    assert abs(moved - want) <= want * REL_FLOAT


@pytest.mark.parametrize("fee,spacing", [(500, 10), (3000, 60), (10000, 200)])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
def test_v3_swap(side, size, fee, spacing):
    lp = build_v3(fee, spacing)
    full = 887272 // spacing * spacing
    liquidity, root = int(lp.liquidity), int(lp.slot0.sqrtPriceX96)
    reserve = 1234.5 if side == 0 else 2345678.75
    amount = reserve * float(size)
    want, want_root, _ = ref.v3_swap(
        wei(amount), side == 0, root, liquidity, fee,
        {-full: liquidity, full: -liquidity})

    token = uni_tokens(lp)[side]
    assert_rel(Swap().apply(lp, token, "u", amount), want, REL_FLOAT)
    assert int(lp.slot0.sqrtPriceX96) == want_root


@pytest.mark.parametrize("primitive", ["DetectMEV", "CalculateSlippage"])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
def test_v3_quote(side, size, primitive):
    """The read-only quote the primitives use, against the same reference."""
    lp = build_v3()
    base = int(lp.liquidity)
    amount = (1234.5 if side == 0 else 2345678.75) * float(size)
    want, _, _ = ref.v3_swap(
        wei(amount), side == 0, int(lp.slot0.sqrtPriceX96), base, 3000,
        {-887220: base, 887220: -base})
    token = uni_tokens(lp)[side]
    if primitive == "DetectMEV":
        got = DetectMEV().apply(
            lp, token, amount, 0.0, -887220, 887220).theoretical_output
    else:
        got = amount * CalculateSlippage().apply(
            lp, token, amount, -887220, 887220).execution_price
    assert_rel(got, want, REL_FLOAT)


def two_range_pool(side):
    """A second, narrow position, and a swap that leaves its range part-way."""
    from defipy.process.liquidity import AddLiquidity

    lp = build_v3()
    base = int(lp.liquidity)
    tick = lp.slot0.tick
    lwr, upr = (tick // 60 - 3) * 60, (tick // 60 + 4) * 60
    AddLiquidity().apply(lp, uni_tokens(lp)[0], "narrow", 100.0, lwr, upr)
    narrow = int(lp.liquidity) - base
    assert narrow > base / 10
    amount = 200.0 if side == 0 else 380000.0
    want = ref.v3_swap(
        wei(amount), side == 0, int(lp.slot0.sqrtPriceX96), base + narrow,
        3000, {-887220: base, lwr: narrow, upr: -narrow, 887220: -base})
    assert want[2] == base, "the swap should have crossed a tick"
    return lp, uni_tokens(lp)[side], amount, want


@pytest.mark.parametrize("side", [0, 1])
def test_v3_swap_across_ticks(side):
    lp, token, amount, (want, want_root, want_liquidity) = two_range_pool(side)
    assert_rel(Swap().apply(lp, token, "u", amount), want, REL_FLOAT)
    assert int(lp.slot0.sqrtPriceX96) == want_root
    assert int(lp.liquidity) == want_liquidity


@pytest.mark.parametrize("side", [0, 1])
def test_v3_quote_across_ticks(side):
    lp, token, amount, (want, _, _) = two_range_pool(side)
    got = DetectMEV().apply(lp, token, amount, 0.0, -887220, 887220)
    assert_rel(got.theoretical_output, want, REL_FLOAT)


def impact(side, root, new_root):
    """Fall in the price of the token paid in, from two sqrtPriceX96."""
    ratio = Fraction(new_root, root) if side == 0 else Fraction(root, new_root)
    return 1 - ratio ** 2


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
def test_v3_price_impact(side, size):
    lp = build_v3()
    base, root = int(lp.liquidity), int(lp.slot0.sqrtPriceX96)
    amount = (1234.5 if side == 0 else 2345678.75) * float(size)
    _, new_root, _ = ref.v3_swap(
        wei(amount), side == 0, root, base, 3000,
        {-887220: base, 887220: -base})
    got = CalculateSlippage().apply(lp, uni_tokens(lp)[side], amount)
    want = impact(side, root, new_root)
    assert abs(Fraction(got.price_impact_pct) - want) <= ABS_IMPACT


@pytest.mark.parametrize("side", [0, 1])
def test_v3_price_impact_across_ticks(side):
    lp, token, amount, (_, new_root, _) = two_range_pool(side)
    want = impact(side, int(lp.slot0.sqrtPriceX96), new_root)
    got = CalculateSlippage().apply(lp, token, amount)
    assert abs(Fraction(got.price_impact_pct) - want) <= ABS_IMPACT


@pytest.mark.parametrize("side", [0, 1])
def test_v3_trade_primitives_need_no_ticks(side):
    lp, token, amount, _ = two_range_pool(side)
    ticks = (-887220, 887220)
    slippage, mev = CalculateSlippage(), DetectMEV()
    assert slippage.apply(lp, token, amount) == slippage.apply(
        lp, token, amount, *ticks)
    assert mev.apply(lp, token, amount, 0.0) == mev.apply(
        lp, token, amount, 0.0, *ticks)


@pytest.mark.parametrize("w0", [0.5, 0.8, 0.3])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("fee,raw_fee", [
    (None, 25 * 10 ** 14), (0.0001, 10 ** 14), (0.003, 3 * 10 ** 15),
    (0.1, 10 ** 17)])
def test_balancer_swap(side, size, w0, fee, raw_fee):
    lp = build_balancer(w0, fee)
    tokens = vault_tokens(lp)
    balances = [wei(b) for b in lp.tkn_reserves.values()]
    weights = [wei(w0), WEI - wei(w0)]
    amount = float(balances[side] * size / WEI)
    want = ref.balancer_out_given_in(
        wei(amount), balances[side], weights[side],
        balances[1 - side], weights[1 - side], fee=raw_fee)

    got = Swap().apply(lp, tokens[side], tokens[1 - side], "u", amount)
    err = abs(Fraction(float(got["tkn_out_amt"])) * WEI - want)
    assert err <= balances[1 - side] * BALANCER_POW_ERROR, float(
        err / balances[1 - side])


@pytest.mark.parametrize("reserves", [(1e6, 1e6), (1.3e6, 0.7e6)])
@pytest.mark.parametrize("amp", [10, 100, 2000])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("fee,raw_fee", [
    (None, 10 ** 6), (0.0004, 4 * 10 ** 6), (0.01, 10 ** 8)])
def test_stableswap_swap(side, size, amp, reserves, fee, raw_fee):
    lp = build_stableswap(amp, reserves, fee)
    tokens = vault_tokens(lp)
    balances = [int(b) for b in lp.math_pool.balances]
    amount = float(balances[side] * size / WEI)
    want = ref.curve_exchange(
        side, 1 - side, wei(amount), balances, amp, fee=raw_fee)

    got = Swap().apply(lp, tokens[side], tokens[1 - side], "u", amount)
    assert_rel(got["tkn_out_amt"], want, REL_FLOAT)
    # admin fee is zero in the library, so the LPs keep the whole fee
    after = [int(b) for b in lp.math_pool.balances]
    assert after[side] == balances[side] + wei(amount)
    assert after[1 - side] == balances[1 - side] - want


# ─── Price moves ────────────────────────────────────────────────────────────

def scaled_root(root, alpha):
    """sqrt(price) after price is multiplied by alpha."""
    return isqrt(root * root * alpha.numerator // alpha.denominator)


@pytest.mark.parametrize("move", MOVES)
def test_v2_price_move(move):
    lp = build_v2()
    r0, r1 = int(lp.reserve0), int(lp.reserve1)
    alpha = 1 + move
    # arbitrage to the new price along x * y = k
    x = isqrt(r0 * r0 * alpha.denominator // alpha.numerator)
    y = isqrt(r1 * r1 * alpha.numerator // alpha.denominator)
    price = Fraction(r1, r0) * alpha
    want = SHARE * (x + y / price)
    hold = SHARE * (r0 + r1 / price)

    size = lp.get_liquidity() * float(SHARE)
    got = SimulatePriceMove().apply(lp, float(move), size)
    assert_rel(got.new_value, want, REL_MOVE)
    assert abs(got.il_at_new_price - float(want / hold - 1)) <= ABS_IL


@pytest.mark.parametrize("ticks", [(-887220, 887220), (69060, 80040),
                                   (74940, 76020)])
@pytest.mark.parametrize("move", MOVES)
def test_v3_price_move(move, ticks):
    """Includes moves that leave the narrower ranges on either side."""
    lp = build_v3()
    root = int(lp.slot0.sqrtPriceX96)
    sa, sb = (ref.v3_sqrt_ratio_at_tick(t) for t in ticks)
    new_root = scaled_root(root, 1 + move)
    size = 1000.0
    liquidity = wei(size)

    def amounts(s):
        s = min(max(s, sa), sb)
        return (ref.v3_amount0(s, sb, liquidity),
                ref.v3_amount1(sa, s, liquidity))

    price = Fraction(new_root * new_root, ref.Q96 ** 2)
    x, y = amounts(new_root)
    want = x + y / price
    x0, y0 = amounts(root)
    hold = x0 + y0 / price

    got = SimulatePriceMove().apply(lp, float(move), size, *ticks)
    assert_rel(got.new_value, want, REL_MOVE)
    assert abs(got.il_at_new_price - float(want / hold - 1)) <= ABS_IL


@pytest.mark.parametrize("w0", [0.5, 0.8, 0.3])
@pytest.mark.parametrize(
    "move", [Fraction(-3, 10), Fraction(-1, 10), Fraction(-1, 1000),
             Fraction(1, 1000), Fraction(1, 10), Fraction(3, 10)])
def test_balancer_price_move(move, w0):
    """Swap to the new price through _calcOutGivenIn, fee off."""
    lp = build_balancer(w0)
    balances = [wei(b) for b in lp.tkn_reserves.values()]
    weights = [wei(w0), WEI - wei(w0)]
    alpha = 1 + move

    def spot(b):
        return Fraction(b[1] * weights[0], b[0] * weights[1])

    target = spot(balances) * alpha
    side = 0 if move < 0 else 1

    def after(amount):
        b = list(balances)
        b[side] += amount
        b[1 - side] -= ref.balancer_out_given_in(
            amount, balances[side], weights[side],
            balances[1 - side], weights[1 - side])
        return b

    lo, hi = 0, balances[side] * 3 // 10
    assert (spot(after(hi)) - target) * (1 if side else -1) >= 0
    while hi - lo > 1:
        mid = (lo + hi) // 2
        reached = (spot(after(mid)) - target) * (1 if side else -1) >= 0
        lo, hi = (lo, mid) if reached else (mid, hi)
    b = after(hi)
    want = SHARE * (b[0] * target + b[1])
    hold = SHARE * (balances[0] * target + balances[1])

    got = SimulateBalancerPriceMove().apply(
        lp, float(move), lp.pool_shares * float(SHARE))
    assert_rel(got.new_value, want, REL_MOVE)
    assert abs(got.il_at_new_price - float(want / hold - 1)) <= ABS_IL


STABLE_MOVES = [Fraction(-1, 50), Fraction(-1, 1000), Fraction(1, 1000),
                Fraction(1, 50)]


def stableswap_after(lp, amp, alpha):
    """(value, hold value) of the whole pool in coin 1 at the new price."""
    balances = [int(b) for b in lp.math_pool.balances]
    b = ref.curve_pool_at_price(
        balances, amp, alpha.numerator * 10 ** 36 // alpha.denominator)
    return b[0] * alpha + b[1], balances[0] * alpha + balances[1]


@pytest.mark.parametrize("amp", [10, 100])
@pytest.mark.parametrize("move", STABLE_MOVES)
def test_stableswap_price_move_il(move, amp):
    lp = build_stableswap(amp)
    value, hold = stableswap_after(lp, amp, 1 + move)
    got = SimulateStableswapPriceMove().apply(lp, float(move), 200000.0)
    assert abs(got.il_at_new_price - float(value / hold - 1)) <= ABS_IL


@pytest.mark.parametrize("amp", [10, 100])
@pytest.mark.parametrize("move", STABLE_MOVES)
def test_stableswap_price_move_value(move, amp):
    lp = build_stableswap(amp)
    value, _ = stableswap_after(lp, amp, 1 + move)
    got = SimulateStableswapPriceMove().apply(lp, float(move), 200000.0)
    assert_rel(got.new_value, SHARE * value, REL_MOVE)


@pytest.mark.parametrize("amp", [10, 100])
def test_stableswap_depeg_value(amp):
    lp = build_stableswap(amp)
    got = AssessDepegRisk().apply(
        lp, 200000.0, vault_tokens(lp)[0], depeg_levels=[0.02])
    value, hold = stableswap_after(lp, amp, Fraction(98, 100))
    assert_rel(got.scenarios[0].lp_value_at_depeg, SHARE * value, REL_MOVE)
    assert_rel(got.scenarios[0].hold_value_at_depeg, SHARE * hold, REL_MOVE)
