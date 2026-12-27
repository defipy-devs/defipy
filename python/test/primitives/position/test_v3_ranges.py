# ─────────────────────────────────────────────────────────────────────────────
# Apache 2.0 License (DeFiPy)
# ─────────────────────────────────────────────────────────────────────────────
# Copyright 2023–2026 Ian Moore
# Email: defipy.devs@gmail.com
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License

"""Position primitives on concentrated V3 ranges, checked against the token
amounts of the position (V3 whitepaper 6.29, 6.30)."""

from math import sqrt

import pytest

from uniswappy.erc import ERC20
from uniswappy.cpt.factory import UniswapFactory
from uniswappy.utils.data import UniswapExchangeData
from uniswappy.process.join import Join
from uniswappy.process.swap import Swap

from python.prod.primitives.position import (
    AnalyzePosition, FindBreakEvenPrice, SimulatePriceMove,
)

USER = "user0"
RANGES = [
    (45000, 47100),      # about 90 to 111, around the price of 100
    (45900, 48000),      # about 98.5 to 121.5
    (-887220, 887220),   # full range
]


def _build(lwr, upr):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = "V3", tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, 1000, 100000, lwr, upr)
    return lp, eth, dai


def _amounts(price, L, lwr, upr):
    a, b = 1.0001 ** (lwr / 2), 1.0001 ** (upr / 2)
    s = min(max(sqrt(price), a), b)
    return L * (1 / s - 1 / b), L * (s - a)


def _value(price, x, y):
    """In token0."""
    return x + y / price


@pytest.mark.parametrize("lwr, upr", RANGES)
@pytest.mark.parametrize("move", [-0.40, -0.05, 0.05, 0.40])
def test_simulate_price_move(lwr, upr, move):
    lp, _, _ = _build(lwr, upr)
    L, new_price = 10.0, 100 * (1 + move)
    result = SimulatePriceMove().apply(lp, move, L, lwr, upr)

    value = _value(new_price, *_amounts(new_price, L, lwr, upr))
    hold = _value(new_price, *_amounts(100, L, lwr, upr))
    assert result.new_value == pytest.approx(value, rel = 1e-6)
    assert result.il_at_new_price == pytest.approx(value / hold - 1, abs = 1e-7)


@pytest.mark.parametrize("lwr, upr", RANGES)
def test_analyze_position_no_loss_at_entry(lwr, upr):
    lp, _, _ = _build(lwr, upr)
    result = AnalyzePosition().apply(
        lp, 10.0, *_amounts(100, 10.0, lwr, upr), lwr, upr)
    assert result.il_percentage == pytest.approx(0, abs = 1e-9)
    assert result.fee_income == pytest.approx(0, abs = 1e-6)


@pytest.mark.parametrize("lwr, upr", RANGES)
def test_analyze_position_after_a_trade(lwr, upr):
    # Entry amounts at 100, pool since moved. No fees reach the position's
    # paper value on V3, so the loss is the whole gap to holding.
    lp, eth, dai = _build(lwr, upr)
    entry = _amounts(100, 10.0, lwr, upr)
    Swap().apply(lp, dai, USER, 0.3 * lp.get_reserve(dai))
    price = lp.get_price(eth)
    assert price > 100.1

    result = AnalyzePosition().apply(lp, 10.0, *entry, lwr, upr)
    expected = (_value(price, *_amounts(price, 10.0, lwr, upr))
                / _value(price, *entry) - 1)
    assert result.il_percentage == pytest.approx(expected, abs = 1e-7)
    assert result.il_with_fees == pytest.approx(expected, abs = 1e-7)


def test_analyze_position_single_token_deposit():
    # Deposited as DAI only, below the then price; ETH has since fallen
    # to 100, the middle of the range.
    lwr, upr = RANGES[0]
    lp, _, _ = _build(lwr, upr)
    entry = _amounts(1e6, 10.0, lwr, upr)
    assert entry[0] == 0
    result = AnalyzePosition().apply(lp, 10.0, *entry, lwr, upr)
    expected = _value(100, *_amounts(100, 10.0, lwr, upr)) / _value(100, *entry) - 1
    assert expected < -0.01
    assert result.il_percentage == pytest.approx(expected, abs = 1e-7)


@pytest.mark.parametrize("lwr, upr", RANGES)
@pytest.mark.parametrize("fee_share", [0.0005, 0.02, 0.6])
def test_break_even_prices(lwr, upr, fee_share):
    # At both prices the fees make up the gap to holding exactly. The larger
    # fees push the prices past the edges of the narrow ranges.
    lp, _, _ = _build(lwr, upr)
    L = 10.0
    entry = _amounts(100, L, lwr, upr)
    fees = fee_share * entry[0]
    result = FindBreakEvenPrice().apply(lp, L, fees, lwr, upr)
    assert result.break_even_price_down < 100 < result.break_even_price_up
    for price in (result.break_even_price_down, result.break_even_price_up):
        gap = _value(price, *entry) - _value(price, *_amounts(price, L, lwr, upr))
        assert gap == pytest.approx(fees, rel = 1e-5)


def test_break_even_upside_hedged_at_full_token0():
    # Above the range the gap to holding tends to the token0 put in.
    lwr, upr = RANGES[0]
    lp, _, _ = _build(lwr, upr)
    x0, _ = _amounts(100, 10.0, lwr, upr)
    hedged = FindBreakEvenPrice().apply(lp, 10.0, 1.01 * x0, lwr, upr)
    assert hedged.upside_hedged and hedged.break_even_price_up is None
    assert not FindBreakEvenPrice().apply(
        lp, 10.0, 0.99 * x0, lwr, upr).upside_hedged


def test_break_even_out_of_range_raises():
    lp, _, _ = _build(*RANGES[2])
    with pytest.raises(ValueError, match = "not inside"):
        FindBreakEvenPrice().apply(lp, 10.0, 0.1, 46500, 47100)
