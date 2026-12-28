"""Every primitive against every pool type.

Each (primitive, pool type) pair must either return a correct result or raise
UnsupportedPoolTypeError (a ValueError) naming the pool type as unsupported.

Expected values are computed here from the pool's raw state with closed-form
formulas, not with the library's own pricing or impermanent-loss functions.
Each supported pair runs on a freshly built twin and again after a swap,
because a pool at its entry price hides most errors (IL, fees and price
moves are all zero). Balancer runs at 50/50 and 80/20 weights.
"""

import math

import pytest

import defipy.primitives as primitives
from defipy.primitives.comparison import CompareFeeTiers, CompareProtocols
from defipy.primitives.execution import CalculateSlippage, DetectMEV
from defipy.primitives.optimization import (
    EvaluateRebalance, EvaluateTickRanges, OptimalDepositSplit,
)
from defipy.primitives.pool_health import (
    CheckPoolHealth, DetectFeeAnomaly, DetectRugSignals,
)
from defipy.primitives.portfolio import AggregatePortfolio
from defipy.primitives.position import (
    AnalyzeBalancerPosition, AnalyzePosition, AnalyzeStableswapPosition,
    FindBreakEvenPrice, FindBreakEvenTime, SimulateBalancerPriceMove,
    SimulatePriceMove, SimulateStableswapPriceMove,
)
from defipy.primitives.risk import AssessDepegRisk, CheckTickRangeStatus
from defipy.process.swap import Swap
from defipy.twin import BalancerPoolSnapshot, MockProvider, StateTwinBuilder
from defipy.utils.data import (
    FeeTierCandidate, PortfolioPosition, TickRangeCandidate,
)

V2, V3, BAL, SS = "uniswap_v2", "uniswap_v3", "balancer", "stableswap"
POOL_TYPES = (V2, V3, BAL, SS)

# Each pool type's variants; a cell passes only if all of them pass.
VARIANTS = {
    V2: ("fresh", "traded"),
    V3: ("fresh", "traded"),
    BAL: ("fresh", "traded", "fresh_80_20", "traded_80_20"),
    SS: ("fresh", "traded"),
}

FULL_RANGE = (-887220, 887220)
SHARE = 0.1           # the position under test owns 10% of the pool
REL = 1e-9
SWAP_IN = {V2: 100.0, V3: 100.0, BAL: 100.0, SS: 50000.0}


def approx(value, rel=REL, abs_=1e-9):
    return pytest.approx(value, rel=rel, abs=abs_)


class Pool:
    """A built twin plus the raw facts the expected values are derived from."""

    def __init__(self, kind, variant):
        self.kind = kind
        self.traded = variant.startswith("traded")
        builder = StateTwinBuilder()
        if kind == BAL and variant.endswith("80_20"):
            snapshot = BalancerPoolSnapshot(
                pool_id="eth_dai_balancer_80_20",
                token0_name="ETH", token1_name="DAI",
                reserve0=1000.0, reserve1=100000.0,
                weight0=0.8, weight1=0.2,
            )
        else:
            recipe = {V2: "eth_dai_v2", V3: "eth_dai_v3",
                      BAL: "eth_dai_balancer_50_50",
                      SS: "usdc_dai_stableswap_A10"}[kind]
            snapshot = MockProvider().snapshot(recipe)
        lp = self.lp = builder.build(snapshot)

        if kind in (V2, V3):
            tokens = lp.factory.token_from_exchange[lp.name]
            self.t0, self.t1 = tokens[lp.token0], tokens[lp.token1]
        else:
            names = list(lp.tkn_reserves)
            self.t0, self.t1 = (lp.vault.get_token(n) for n in names)

        if self.traded:
            if kind in (V2, V3):
                Swap().apply(lp, self.t0, "trader", SWAP_IN[kind])
            else:
                Swap().apply(lp, self.t0, self.t1, "trader", SWAP_IN[kind])

        if kind in (V2, V3):
            self.ticks = FULL_RANGE if kind == V3 else (None, None)
            self.lp_amt = SHARE * lp.get_liquidity()
            self.r0 = lp.get_reserve(self.t0)
            self.r1 = lp.get_reserve(self.t1)
            if kind == V2:
                # price of token0 in token1
                self.price = self.r1 / self.r0
                self.x = SHARE * self.r0
            else:
                sqrt_p = lp.slot0.sqrtPriceX96 / 2 ** 96
                self.price = sqrt_p ** 2
                # full-range position: token0 = L / sqrt(P)
                self.x = self.lp_amt / sqrt_p
            self.value = 2 * self.x                   # in token0
            self.entry = (100.0, 10000.0)
        else:
            self.ticks = (None, None)
            self.r0, self.r1 = (lp.tkn_reserves[n] for n in names)
            if kind == BAL:
                self.w0 = lp.tkn_weights[names[0]]
                self.w1 = 1.0 - self.w0
                self.lp_amt = SHARE * lp.pool_shares
                self.price = (self.r1 / self.w1) / (self.r0 / self.w0)
                self.value = SHARE * (self.r0 * self.price + self.r1)  # token1
                self.entry = (100.0, 10000.0)
            else:
                self.lp_amt = SHARE * lp.math_pool.tokens / 1e18
                self.entry = (10000.0, 10000.0)

    def position(self):
        return PortfolioPosition(
            lp=self.lp, lp_init_amt=self.lp_amt,
            entry_x_amt=self.entry[0], entry_y_amt=self.entry[1],
            entry_amounts=list(self.entry),
            lwr_tick=self.ticks[0], upr_tick=self.ticks[1],
        )


# ─── Formulas ───────────────────────────────────────────────────────────────

def il_constant_product(alpha):
    return 2 * math.sqrt(alpha) / (1 + alpha) - 1


def il_weighted(alpha, w):
    return alpha ** w / (w * alpha + 1 - w) - 1


def cp_amount_out(amount_in, reserve_in, reserve_out):
    """Constant product with the 0.3% fee (float form)."""
    net = amount_in * 0.997
    return net * reserve_out / (reserve_in + net)


def analyze_alpha(p):
    return p.price / (p.entry[1] / p.entry[0])


# ─── One (call, check) pair per primitive ───────────────────────────────────

def analyze_position(p):
    r = AnalyzePosition().apply(p.lp, p.lp_amt, *p.entry, *p.ticks)
    assert r.current_value == approx(p.value)
    assert r.il_percentage == approx(il_constant_product(analyze_alpha(p)))


def analyze_balancer(p):
    r = AnalyzeBalancerPosition().apply(p.lp, p.lp_amt, *p.entry)
    entry_price = (p.entry[1] / p.w1) / (p.entry[0] / p.w0)
    assert r.current_value == approx(p.value)
    assert r.il_percentage == approx(il_weighted(p.price / entry_price, p.w0))


def analyze_stableswap(p):
    r = AnalyzeStableswapPosition().apply(p.lp, p.lp_amt, list(p.entry))
    assert r.per_token_current == approx([SHARE * p.r0, SHARE * p.r1])
    if p.traded:
        assert r.il_percentage < 0
    else:
        assert r.current_value == approx(20000.0)
        assert r.il_percentage == approx(0.0)


def simulate_price_move(p):
    r = SimulatePriceMove().apply(p.lp, -0.3, p.lp_amt, *p.ticks)
    assert r.new_value == approx(p.value / math.sqrt(0.7))
    assert r.value_change_pct == approx(1 / math.sqrt(0.7) - 1)


def simulate_balancer(p):
    r = SimulateBalancerPriceMove().apply(p.lp, -0.3, p.lp_amt)
    assert r.new_value == approx(p.value * 0.7 ** p.w0)


def simulate_stableswap(p):
    if p.kind == SS and p.traded:
        # only defined from a balanced pool
        with pytest.raises(ValueError, match="already off peg"):
            SimulateStableswapPriceMove().apply(p.lp, 0.0, p.lp_amt)
        return
    r = SimulateStableswapPriceMove().apply(p.lp, 0.0, p.lp_amt)
    assert r.value_change_pct == approx(0.0), "a 0% price move changed value"
    down = SimulateStableswapPriceMove().apply(p.lp, -0.001, p.lp_amt)
    assert down.value_change_pct < 0


def find_break_even_price(p):
    fee = 0.01 * getattr(p, "x", 100.0)
    r = FindBreakEvenPrice().apply(p.lp, p.lp_amt, fee, *p.ticks)
    assert r.break_even_alpha_down == approx(1 / 1.1 ** 2)
    assert r.break_even_alpha_up == approx(1 / 0.9 ** 2)
    assert r.break_even_price_down == approx(p.price / 1.1 ** 2)


def find_break_even_time(p):
    r = FindBreakEvenTime().apply(p.lp, p.lp_amt, *p.entry, 30, *p.ticks)
    hold = p.entry[0] + p.entry[1] / p.price
    il = il_constant_product(analyze_alpha(p))
    assert r.current_il_drag == approx(max(0.0, -il) * hold, rel=1e-6)


def expected_health(p):
    fee0 = 0.003 * SWAP_IN[p.kind] if p.traded else 0.0
    return dict(
        spot_price=p.price, reserve0=p.r0, reserve1=p.r1,
        tvl_in_token0=p.r0 + p.r1 / p.price,
        total_fee0=fee0, total_fee1=0.0,
    )


def assert_health(health, p):
    if p.traded:
        assert health.reserve0 == approx(1000.0 + SWAP_IN[p.kind])
    for name, want in expected_health(p).items():
        assert getattr(health, name) == approx(want), name


def check_pool_health(p):
    assert_health(CheckPoolHealth().apply(p.lp), p)


def detect_rug_signals(p):
    r = DetectRugSignals().apply(p.lp)
    assert r.single_sided_concentration is True
    assert r.inactive_with_liquidity is (p.kind == V2 and not p.traded)
    assert_health(r.pool_health, p)


def detect_fee_anomaly(p):
    r = DetectFeeAnomaly().apply(p.lp, p.t0, 10.0)
    assert r.actual_output == approx(cp_amount_out(10.0, p.r0, p.r1))
    assert r.anomaly_detected is False


def calculate_slippage(p):
    r = CalculateSlippage().apply(p.lp, p.t0, 10.0, *p.ticks)
    out = cp_amount_out(10.0, p.r0, p.r1) if p.kind == V2 else None
    if p.kind == V3:
        root = math.sqrt(p.price)
        liquidity = p.lp.get_liquidity()
        out = cp_amount_out(10.0, liquidity / root, liquidity * root)
    assert r.spot_price == approx(p.price)
    assert r.execution_price == approx(out / 10.0)
    assert r.slippage_pct == approx((p.price - out / 10.0) / p.price)


def detect_mev(p):
    out = cp_amount_out(10.0, p.r0, p.r1)
    if p.kind == V3:
        root = math.sqrt(p.price)
        liquidity = p.lp.get_liquidity()
        out = cp_amount_out(10.0, liquidity / root, liquidity * root)
    r = DetectMEV().apply(p.lp, p.t0, 10.0, 0.9 * out, *p.ticks)
    assert r.theoretical_output == approx(out)
    assert r.likely_frontrun is True


def check_tick_range(p):
    r = CheckTickRangeStatus().apply(p.lp, *FULL_RANGE)
    assert r.current_tick == math.floor(math.log(p.price) / math.log(1.0001))
    assert r.in_range is True


def evaluate_tick_ranges(p):
    lwr, upr = 40020, 52020
    r = EvaluateTickRanges().apply(p.lp, [TickRangeCandidate(lwr, upr, "a")])
    sa, sb = 1.0001 ** (lwr / 2), 1.0001 ** (upr / 2)
    s = math.sqrt(p.price)
    assert r.ranges[0].capital_efficiency == approx(2 / (2 - sa / s - s / sb))


def optimal_deposit_split(p):
    r = OptimalDepositSplit().apply(p.lp, p.t0, 10.0)
    out = cp_amount_out(r.swap_amount_in, p.r0, p.r1)
    assert r.swap_amount_out == approx(out)
    # what is left matches the post-swap reserve ratio
    assert r.deposit_amount_out / r.deposit_amount_in == approx(
        (p.r1 - out) / (p.r0 + r.swap_amount_in), rel=1e-6)


def evaluate_rebalance(p):
    r = EvaluateRebalance().apply(p.lp, p.t0, p.lp_amt)
    assert r.current_value == approx(2 * SHARE * p.r0)
    assert r.withdrawal_swap_amount_out == approx(cp_amount_out(
        SHARE * p.r1, (1 - SHARE) * p.r1, (1 - SHARE) * p.r0))


def compare_fee_tiers(p):
    r = CompareFeeTiers().apply(
        [FeeTierCandidate(p.lp, p.lp_amt, *FULL_RANGE, name="a")])
    tvl = p.r0 + p.r1 / p.price
    assert r.tiers[0].pool_tvl_in_token0 == approx(tvl)
    if p.traded:
        assert r.tiers[0].observed_fee_yield == approx(0.3 / tvl)
    else:
        assert r.tiers[0].observed_fee_yield is None


def aggregate_portfolio(p):
    r = AggregatePortfolio().apply([p.position()])
    assert r.numeraire == p.t0.token_name
    if p.kind == BAL:
        # total_value must be in the numeraire the result names (token0)
        assert r.total_value == approx(p.value / p.price)
    elif p.kind == SS:
        single = AnalyzeStableswapPosition().apply(
            p.lp, p.lp_amt, list(p.entry))
        assert r.total_value == approx(single.current_value)
    else:
        assert r.total_value == approx(p.value)


def compare_protocols(p):
    r = CompareProtocols().apply(p.lp, p.lp, 10.0)
    m = r.pool_a
    assert m.protocol == p.kind
    assert r.il_advantage in ("tied", None)
    if p.kind in (V2, V3):
        assert m.tvl_in_token_in == approx(p.r0 + p.r1 / p.price)
        assert m.slippage_at_amount is not None
    elif p.kind == BAL:
        assert m.tvl_in_token_in == approx(p.r0 + p.r1 / p.price)
        assert m.il_at_shock == approx(
            0.5 * (abs(il_weighted(1.1, p.w0)) + abs(il_weighted(0.9, p.w0))))
    else:
        assert m.tvl_in_token_in == approx(p.r0 + p.r1)
    if p.kind == V2:
        assert m.il_at_shock == approx(0.5 * (
            abs(il_constant_product(1.1)) + abs(il_constant_product(0.9))))


def assess_depeg_risk(p):
    r = AssessDepegRisk().apply(p.lp, p.lp_amt, p.t0)
    assert r.depeg_token == p.t0.token_name
    reachable = [s for s in r.scenarios if s.il_pct is not None]
    assert reachable
    for s in r.scenarios:
        assert s.v2_il_comparison == approx(il_constant_product(s.peg_price))
    for s in reachable:
        assert s.il_pct < 0


# ─── The matrix ─────────────────────────────────────────────────────────────

# primitive name -> (check, pool types it supports)
MATRIX = {
    "AnalyzePosition": (analyze_position, {V2, V3}),
    "AnalyzeBalancerPosition": (analyze_balancer, {BAL}),
    "AnalyzeStableswapPosition": (analyze_stableswap, {SS}),
    "SimulatePriceMove": (simulate_price_move, {V2, V3}),
    "SimulateBalancerPriceMove": (simulate_balancer, {BAL}),
    "SimulateStableswapPriceMove": (simulate_stableswap, {SS}),
    "FindBreakEvenPrice": (find_break_even_price, {V2, V3}),
    "FindBreakEvenTime": (find_break_even_time, {V2, V3}),
    "CheckPoolHealth": (check_pool_health, {V2, V3}),
    "DetectRugSignals": (detect_rug_signals, {V2, V3}),
    "DetectFeeAnomaly": (detect_fee_anomaly, {V2}),
    "CalculateSlippage": (calculate_slippage, {V2, V3}),
    "DetectMEV": (detect_mev, {V2, V3}),
    "CheckTickRangeStatus": (check_tick_range, {V3}),
    "EvaluateTickRanges": (evaluate_tick_ranges, {V3}),
    "OptimalDepositSplit": (optimal_deposit_split, {V2}),
    "EvaluateRebalance": (evaluate_rebalance, {V2}),
    "CompareFeeTiers": (compare_fee_tiers, {V3}),
    "CompareProtocols": (compare_protocols, {V2, V3, BAL, SS}),
    "AggregatePortfolio": (aggregate_portfolio, {V2, V3, BAL, SS}),
    "AssessDepegRisk": (assess_depeg_risk, {SS}),
}


def assert_unsupported(name, check, pool):
    """Refused with the one shared error, naming the primitive called."""
    with pytest.raises(ValueError) as info:
        check(pool)
    assert type(info.value).__name__ == "UnsupportedPoolTypeError", info.value
    assert str(info.value).startswith(
        name + ": not supported for this pool type")


def test_matrix_covers_every_primitive():
    exported = {
        name for name in dir(primitives)
        if isinstance(getattr(primitives, name), type)
        and getattr(primitives, name).__module__.startswith(
            "defipy.primitives")
        and not issubclass(getattr(primitives, name), Exception)
    }
    assert exported == set(MATRIX)


@pytest.mark.parametrize("kind", POOL_TYPES)
@pytest.mark.parametrize("name", list(MATRIX))
def test_pool_type_matrix(name, kind):
    check, supported = MATRIX[name]
    for variant in VARIANTS[kind]:
        pool = Pool(kind, variant)
        if kind in supported:
            check(pool)
        else:
            assert_unsupported(name, check, pool)
