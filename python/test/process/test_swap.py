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

import pytest

from uniswappy.erc import ERC20
from uniswappy.cpt.factory import UniswapFactory
from uniswappy.utils.data import UniswapExchangeData
from uniswappy.process.join import Join

from python.prod.process.swap import Swap

USER = "user0"
Q96 = 2 ** 96


def _build_v3():
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = "V3", tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, 1000, 100000, -887220, 887220)
    return lp, eth, dai


@pytest.mark.parametrize("sell_eth, sqrt_limit", [(True, 9.9), (False, 10.1)])
def test_v3_swap_stops_at_price_limit(sell_eth, sqrt_limit):
    lp, eth, dai = _build_v3()
    token, amount = (eth, 100) if sell_eth else (dai, 10000)
    out = Swap().apply(lp, token, USER, amount, int(sqrt_limit * Q96))
    assert lp.slot0.sqrtPriceX96 / Q96 == pytest.approx(sqrt_limit)
    # Liquidity 10000: the output follows from the price move alone.
    expected = 10000 * (10 - 9.9) if sell_eth else 10000 * (1 / 10 - 1 / 10.1)
    assert out == pytest.approx(expected, rel = 1e-4)


def test_v3_swap_without_limit_fills_the_order():
    lp, eth, _ = _build_v3()
    eth_before = lp.get_reserve(eth)
    Swap().apply(lp, eth, USER, 100)
    assert lp.get_reserve(eth) == pytest.approx(eth_before + 100, rel = 1e-3)
