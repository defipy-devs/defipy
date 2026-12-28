"""On-chain contract math in exact integer arithmetic.

Direct ports of the deployed contracts, used only as a reference in tests.
Nothing here may import DeFiPy, uniswappy, balancerpy or stableswappy.

Sources
-------
Uniswap V2   UniswapV2Library.getAmountOut
Uniswap V3   TickMath, SqrtPriceMath, SwapMath.computeSwapStep
Balancer V2  LogExpMath.pow, FixedPoint, WeightedMath._calcOutGivenIn
Curve        3pool-style get_D / get_y / exchange (Ann = A * n)

Solidity's signed division truncates toward zero; see sdiv.
"""

from math import isqrt

ONE = 10 ** 18
Q96 = 2 ** 96


def sdiv(a, b):
    """Solidity int256 division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def ceil_div(a, b):
    return -(-a // b)


# ─── Uniswap V2 ─────────────────────────────────────────────────────────────

def v2_amount_out(amount_in, reserve_in, reserve_out):
    with_fee = amount_in * 997
    return with_fee * reserve_out // (reserve_in * 1000 + with_fee)


# ─── Uniswap V3 ─────────────────────────────────────────────────────────────

_TICK_RATIOS = (
    0xfffcb933bd6fad37aa2d162d1a594001, 0xfff97272373d413259a46990580e213a,
    0xfff2e50f5f656932ef12357cf3c7fdcc, 0xffe5caca7e10e4e61c3624eaa0941cd0,
    0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0,
    0xff2ea16466c96a3843ec78b326b52861, 0xfe5dee046a99a2a811c461f1969c3053,
    0xfcbe86c7900a88aedcffc83b479aa3a4, 0xf987a7253ac413176f2b074cf7815e54,
    0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9,
    0xd097f3bdfd2022b8845ad8f792aa5825, 0xa9f746462d870fdf8a65dc1f90e061e5,
    0x70d869a156d2a1b890bb3df62baf32f7, 0x31be135f97d08fd981231505542fcfa6,
    0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604,
    0x2216e584f5fa1ea926041bedfe98, 0x48a170391f7dc42444e8fa2,
)


def v3_sqrt_ratio_at_tick(tick):
    ratio = 1 << 128
    for bit, factor in enumerate(_TICK_RATIOS):
        if abs(tick) >> bit & 1:
            ratio = ratio * factor >> 128
    if tick > 0:
        ratio = (2 ** 256 - 1) // ratio
    return ceil_div(ratio, 1 << 32)


def v3_amount0(sa, sb, liquidity, round_up=False):
    sa, sb = min(sa, sb), max(sa, sb)
    num = (liquidity << 96) * (sb - sa)
    if round_up:
        return ceil_div(ceil_div(num, sb), sa)
    return num // sb // sa


def v3_amount1(sa, sb, liquidity, round_up=False):
    num = liquidity * abs(sb - sa)
    return ceil_div(num, Q96) if round_up else num // Q96


def v3_swap(amount_in, zero_for_one, sqrt_price, liquidity, fee, ticks):
    """Exact-input swap across initialized ticks.

    ticks: {tick: liquidity_net}. Returns (amount_out, sqrt_price, liquidity).
    """
    remaining, out = amount_in, 0
    while remaining > 0:
        roots = {v3_sqrt_ratio_at_tick(t): net for t, net in ticks.items()}
        if zero_for_one:
            target = max(s for s in roots if s < sqrt_price)
            needed = v3_amount0(target, sqrt_price, liquidity, True)
        else:
            target = min(s for s in roots if s > sqrt_price)
            needed = v3_amount1(sqrt_price, target, liquidity, True)
        less_fee = remaining * (10 ** 6 - fee) // 10 ** 6
        crosses = less_fee >= needed
        if crosses:
            nxt = target
        elif zero_for_one:
            # getNextSqrtPriceFromAmount0RoundingUp
            num = liquidity << 96
            nxt = ceil_div(num * sqrt_price, num + less_fee * sqrt_price)
        else:
            # getNextSqrtPriceFromAmount1RoundingDown
            nxt = sqrt_price + (less_fee << 96) // liquidity
        if zero_for_one:
            out += v3_amount1(nxt, sqrt_price, liquidity)
        else:
            out += v3_amount0(sqrt_price, nxt, liquidity)
        sqrt_price = nxt
        if not crosses:
            return out, sqrt_price, liquidity
        remaining -= needed + ceil_div(needed * fee, 10 ** 6 - fee)
        liquidity += -roots[target] if zero_for_one else roots[target]
    return out, sqrt_price, liquidity


# ─── Balancer V2 ────────────────────────────────────────────────────────────

_E18, _E20, _E36 = 10 ** 18, 10 ** 20, 10 ** 36
_X0, _A0 = 128 * _E18, 38877084059945950922200 * 10 ** 33
_X1, _A1 = 64 * _E18, 6235149080811616882910000000
# (x_n, a_n) for n = 2..11, 20 decimals
_XA = (
    (3200000000000000000000, 7896296018268069516100000000000000),
    (1600000000000000000000, 888611052050787263676000000),
    (800000000000000000000, 298095798704172827474000),
    (400000000000000000000, 5459815003314423907810),
    (200000000000000000000, 738905609893065022723),
    (100000000000000000000, 271828182845904523536),
    (50000000000000000000, 164872127070012814685),
    (25000000000000000000, 128402541668774148407),
    (12500000000000000000, 113314845306682631683),
    (6250000000000000000, 106449445891785942956),
)


def _ln(a):
    if a < _E18:
        return -_ln(_E18 * _E18 // a)
    total = 0
    if a >= _A0 * _E18:
        a //= _A0
        total += _X0
    if a >= _A1 * _E18:
        a //= _A1
        total += _X1
    total *= 100
    a *= 100
    for x, an in _XA:
        if a >= an:
            a = a * _E20 // an
            total += x
    z = (a - _E20) * _E20 // (a + _E20)
    z2 = z * z // _E20
    num = series = z
    for n in (3, 5, 7, 9, 11):
        num = num * z2 // _E20
        series += num // n
    return (total + 2 * series) // 100


def _ln_36(x):
    x *= _E18
    z = sdiv((x - _E36) * _E36, x + _E36)
    z2 = z * z // _E36
    num = series = z
    for n in (3, 5, 7, 9, 11, 13, 15):
        num = sdiv(num * z2, _E36)
        series += sdiv(num, n)
    return series * 2


def _exp(x):
    assert -41 * _E18 <= x <= 130 * _E18
    if x < 0:
        return _E18 * _E18 // _exp(-x)
    first = 1
    if x >= _X0:
        x, first = x - _X0, _A0
    elif x >= _X1:
        x, first = x - _X1, _A1
    x *= 100
    product = _E20
    for xn, an in _XA[:8]:          # exp uses x2..x9 only
        if x >= xn:
            x -= xn
            product = product * an // _E20
    term = x
    series = _E20 + term
    for n in range(2, 13):
        term = term * x // _E20 // n
        series += term
    return product * series // _E20 * first // 100


def balancer_pow(x, y):
    """LogExpMath.pow"""
    if y == 0:
        return _E18
    if x == 0:
        return 0
    if 9 * 10 ** 17 < x < 11 * 10 ** 17:
        ln36 = _ln_36(x)
        whole = sdiv(ln36, _E18)
        product = whole * y + sdiv((ln36 - whole * _E18) * y, _E18)
    else:
        product = _ln(x) * y
    return _exp(sdiv(product, _E18))


def _pow_up(x, y):
    if y == ONE:
        return x
    if y == 2 * ONE:
        return ceil_div(x * x, ONE)
    if y == 4 * ONE:
        square = ceil_div(x * x, ONE)
        return ceil_div(square * square, ONE)
    raw = balancer_pow(x, y)
    return raw + ceil_div(raw * 10000, ONE) + 1


def balancer_out_given_in(amount_in, bal_in, w_in, bal_out, w_out, fee=0):
    """BaseWeightedPool swap: fee off the input (rounded up), then
    WeightedMath._calcOutGivenIn. Weights and fee are 18-decimal ints."""
    amount_in -= ceil_div(amount_in * fee, ONE)
    assert amount_in <= bal_in * 3 // 10, "MAX_IN_RATIO"
    base = ceil_div(bal_in * ONE, bal_in + amount_in)
    power = _pow_up(base, w_in * ONE // w_out)
    return bal_out * max(0, ONE - power) // ONE


# ─── Curve StableSwap ───────────────────────────────────────────────────────

def curve_d(xp, amp):
    n, s = len(xp), sum(xp)
    d, ann = s, amp * n
    for _ in range(255):
        d_p = d
        for x in xp:
            d_p = d_p * d // (x * n)
        prev = d
        d = (ann * s + d_p * n) * d // ((ann - 1) * d + (n + 1) * d_p)
        if abs(d - prev) <= 1:
            break
    return d


def curve_y(i, j, x, xp, amp):
    n = len(xp)
    d, ann = curve_d(xp, amp), amp * n
    c, s = d, 0
    for k in range(n):
        if k == j:
            continue
        xk = x if k == i else xp[k]
        s += xk
        c = c * d // (xk * n)
    c = c * d // (ann * n)
    b = s + d // ann
    y = d
    for _ in range(255):
        prev = y
        y = (y * y + c) // (2 * y + b - d)
        if abs(y - prev) <= 1:
            break
    return y


def curve_exchange(i, j, dx, xp, amp, fee):
    """Amount out for 18-decimal coins. fee is out of 10**10."""
    dy = xp[j] - curve_y(i, j, xp[i] + dx, xp, amp) - 1
    return dy - dy * fee // 10 ** 10


def curve_price(xp, amp):
    """Price of coin 0 in coin 1, times 10**36, for a two-coin pool.

    -dy/dx of the invariant get_D solves:
    Ann (x + y) + D = Ann D + D^3 / (4 x y)
    """
    x, y = xp
    d, ann = curve_d(xp, amp), 2 * amp
    k = d ** 3
    # (Ann + K/(4 x^2 y)) / (Ann + K/(4 x y^2)), cleared of fractions
    num = (4 * ann * x * x * y + k) * y
    den = (4 * ann * x * y * y + k) * x
    return num * 10 ** 36 // den


def curve_pool_at_price(xp, amp, target):
    """Move a two-coin pool to a price (times 10**36) with fee-free swaps.

    Returns the balances where the marginal price first reaches target.
    """
    i = 0 if target < curve_price(xp, amp) else 1
    j = 1 - i

    def after(dx):
        out = list(xp)
        out[i] += dx
        out[j] = curve_y(i, j, out[i], xp, amp)
        return out

    lo, hi = 0, 50 * sum(xp)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        price = curve_price(after(mid), amp)
        reached = price <= target if i == 0 else price >= target
        lo, hi = (lo, mid) if reached else (mid, hi)
    return after(hi)
