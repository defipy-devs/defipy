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

from math import sqrt

import pytest

from uniswappy.erc import ERC20
from uniswappy.cpt.factory import UniswapFactory
from uniswappy.utils.data import UniswapExchangeData
from uniswappy.process.join import Join

from python.prod.primitives.execution import CalculateSlippage
from python.prod.primitives.optimization import EvaluateTickRanges
from python.prod.process.deposit import SwapDeposit
from python.prod.process.liquidity import AddLiquidity, RemoveLiquidity
from python.prod.process.swap import WithdrawSwap
from python.prod.utils.data import TickRangeCandidate

USER = "user0"

# Ranges around a price of 10
RANGES = [
    (-887220, 887220),
    (21960, 24000),    # about 9 to 11
    (22980, 30000),    # about 9.95 to 20
    (16080, 23100),    # about 5 to 10.07
]


def _build_v3(rng):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = "V3", tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, 1000, 10000, *rng)
    return lp, eth, dai


@pytest.mark.parametrize("rng", RANGES)
def test_remove_liquidity_takes_out_the_requested_amount(rng):
    lp, eth, dai = _build_v3(rng)
    a, b = 1.0001 ** (rng[0] / 2), 1.0001 ** (rng[1] / 2)
    dai_per_eth = (sqrt(10) - a) / (1 / sqrt(10) - 1 / b)    # V3 whitepaper 6.29, 6.30
    eth0, dai0 = lp.get_reserve(eth), lp.get_reserve(dai)

    out = RemoveLiquidity().apply(lp, eth, USER, 1, *rng)

    assert out["ETH"] == pytest.approx(1)
    assert out["DAI"] == pytest.approx(dai_per_eth)
    assert eth0 - lp.get_reserve(eth) == pytest.approx(1)
    assert dai0 - lp.get_reserve(dai) == pytest.approx(dai_per_eth)


@pytest.mark.parametrize("rng", RANGES)
@pytest.mark.parametrize("process, sign", [(SwapDeposit, 1), (WithdrawSwap, -1)])
def test_single_token_moves_use_the_given_amount(rng, process, sign):
    lp, eth, dai = _build_v3(rng)
    eth0, dai0 = lp.get_reserve(eth), lp.get_reserve(dai)
    assert process().apply(lp, eth, USER, 10, *rng) == pytest.approx(10)
    assert lp.get_reserve(eth) - eth0 == pytest.approx(10 * sign)
    assert lp.get_reserve(dai) == pytest.approx(dai0)


def test_fee_share_ignores_liquidity_out_of_range():
    lp, eth, _ = _build_v3(RANGES[1])
    candidate = TickRangeCandidate(lwr_tick = 22020, upr_tick = 24060)

    def share():
        return EvaluateTickRanges().apply(lp, [candidate]).ranges[0].fee_capture_pct

    before = share()
    AddLiquidity().apply(lp, eth, "other", 500, 27000, 30000)
    assert share() == before


@pytest.mark.parametrize("fee, spacing", [(500, 10), (3000, 60), (10000, 200)])
def test_slippage_uses_the_pool_fee(fee, spacing):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = "V3", tick_spacing = spacing, fee = fee))
    Join().apply(lp, USER, 1000, 10000, -600000, 600000)
    result = CalculateSlippage().apply(lp, eth, 1e-3, -600000, 600000)
    assert result.slippage_pct == pytest.approx(fee / 1e6, abs = 2e-6)
