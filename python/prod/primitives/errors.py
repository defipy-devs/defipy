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

"""The one error primitives raise for a pool type they cannot handle."""

from uniswappy.utils.data import UniswapExchangeData
from balancerpy.cwpt.exchg import BalancerExchange
from stableswappy.cst.exchg import StableswapExchange

UNISWAP_V2 = "uniswap_v2"
UNISWAP_V3 = "uniswap_v3"
BALANCER = "balancer"
STABLESWAP = "stableswap"

_LABELS = {
    UNISWAP_V2: "Uniswap V2",
    UNISWAP_V3: "Uniswap V3",
    BALANCER: "Balancer",
    STABLESWAP: "Stableswap",
}


class UnsupportedPoolTypeError(ValueError):
    """A primitive was given a pool type it does not support."""


def pool_type_of(lp):
    """Return the pool type of an LP exchange, or its class name if unknown."""
    if isinstance(lp, BalancerExchange):
        return BALANCER
    if isinstance(lp, StableswapExchange):
        return STABLESWAP
    version = getattr(lp, "version", None)
    if version == UniswapExchangeData.VERSION_V2:
        return UNISWAP_V2
    if version == UniswapExchangeData.VERSION_V3:
        return UNISWAP_V3
    return type(lp).__name__


def require_pool_type(primitive, lp, supported, hint=""):
    """Raise UnsupportedPoolTypeError unless lp is one of the supported types."""
    kind = pool_type_of(lp)
    if kind in supported:
        return
    message = "{}: not supported for this pool type ({}); supports {}.".format(
        primitive, _LABELS.get(kind, kind),
        ", ".join(_LABELS[s] for s in supported))
    if hint:
        message = "{} {}".format(message, hint)
    raise UnsupportedPoolTypeError(message)
