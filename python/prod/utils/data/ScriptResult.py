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

from dataclasses import dataclass
from typing import Dict, List, Optional, Union


@dataclass
class ScriptTransaction:
    """One transaction that ExecuteScript has sent.

    Attributes
    ----------
    hash : str
        Transaction hash.
    chain_id : int
        Chain that it was sent to.
    success : Optional[bool]
        Whether it went through. None if forge has no receipt for it: it
        failed, or it wasn't in a block yet when the script stopped. Look
        it up on the chain to find out.
    kind : str
        "CREATE" or "CREATE2" for a new contract, "CALL" for a call.
    contract_address : Optional[str]
        Address of the new contract, or of the one that was called.
    contract_name : Optional[str]
        Name of that contract, if forge knows it.
    function : Optional[str]
        Signature of the function that was called, for instance
        "createPair(address,address)". None for a new contract.
    block_number : Optional[int]
        Block that it is in.
    gas_used : Optional[int]
        Gas that it used.
    gas_price : Optional[int]
        Price of a unit of gas, in wei.
    """
    hash: str
    chain_id: int
    success: Optional[bool]
    kind: str
    contract_address: Optional[str]
    contract_name: Optional[str]
    function: Optional[str]
    block_number: Optional[int]
    gas_used: Optional[int]
    gas_price: Optional[int]


@dataclass
class ScriptResult:
    """What a Solidity script did, as returned by ExecuteScript.

    Attributes
    ----------
    transactions : List[ScriptTransaction]
        The transactions that were sent, in order. Empty if the script
        had nothing to send.
    returns : Dict[str, Union[int, bool, str]]
        What the script's run function returned, by name, or by position
        ("0", "1", ...) for values without a name. Integers and booleans
        are converted, the rest is text as forge writes it. The values
        come from forge's own run of the script, right before it sends
        the transactions. Empty if nothing was sent, as forge doesn't
        save them then.
    """
    transactions: List[ScriptTransaction]
    returns: Dict[str, Union[int, bool, str]]
