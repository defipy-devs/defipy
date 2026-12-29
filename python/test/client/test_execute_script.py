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

"""ExecuteScript reports what a script did, and raises if it failed.

Most tests use a stand-in for forge, so they run without Foundry. The files
that it saves are cut from what forge 1.11 writes. The tests at the end use
the real forge and Anvil, and are skipped if they aren't installed.
"""

import json
import os
import pickle
import shutil
import socket
import subprocess
import sys
import time

import pytest

from defipy import ExecuteScript, ScriptError

RPC_URL = "https://mainnet.infura.io/v3/0123456789abcdef0123456789abcdef"
SCRIPT = "script/Boxes.s.sol"

FAKE_FORGE = """#!{python} -IS
import json, pathlib, sys
plan = json.loads(pathlib.Path("plan.json").read_text())
if sys.argv[1] == "config":
    print(json.dumps({{"broadcast": plan.get("broadcast", "broadcast")}}))
    sys.exit()
pathlib.Path("called_with.json").write_text(json.dumps(sys.argv[1:]))
for name, run in plan.get("saves", {{}}).items():
    file = pathlib.Path(plan.get("broadcast", "broadcast"), name)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(run))
sys.stderr.write(plan.get("stderr", ""))
sys.exit(plan.get("exit", 0))
"""


def _tx(n, sent=True, kind="CALL", function="set(uint256)"):
    return {
        "hash": f"0x{n:064x}" if sent else None,
        "transactionType": kind,
        "contractName": "Box",
        "contractAddress": "0x5fbdb2315678afecb367f032d93f642f64180aa3",
        "function": function,
        "arguments": None,
        "transaction": {"nonce": hex(n), "chainId": "0x7a69"},
        "additionalContracts": [],
        "isFixedGasLimit": False,
    }


def _receipt(n, status="0x1"):
    return {
        "status": status,
        "transactionHash": f"0x{n:064x}",
        "blockNumber": hex(100 + n),
        "gasUsed": "0x5208",
        "effectiveGasPrice": "0x3b9aca00",
        "contractAddress": None,
    }


def _run(txs, receipts, returns=None, chain=31337):
    return {"transactions": txs, "receipts": receipts, "libraries": [], "pending": [],
            "returns": returns or {}, "timestamp": 1798577262776, "chain": chain, "commit": "a854871"}


ONE_CALL = _run([_tx(1)], [_receipt(1)])


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project folder, and a function that says what forge will do in it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    forge = bin_dir / "forge"
    forge.write_text(FAKE_FORGE.format(python=sys.executable))
    forge.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "foundry.toml").write_text("")

    def forge_will(**plan):
        (folder / "plan.json").write_text(json.dumps(plan))
        return ExecuteScript(str(folder))

    forge_will.folder = folder
    return forge_will


def _saved(run, script="Boxes.s.sol", chain=31337):
    return {f"{script}/{chain}/run-latest.json": run}


# ─── What it returns ─────────────────────────────────────────────────────────

def test_returns_the_transactions_with_their_receipts(project):
    exe = project(saves=_saved(_run([_tx(1, kind="CREATE", function=None), _tx(2)], [_receipt(2), _receipt(1)])))
    result = exe.apply(SCRIPT, RPC_URL)

    created, called = result.transactions
    assert created.hash == f"0x{1:064x}"
    assert (created.kind, created.contract_name, created.function) == ("CREATE", "Box", None)
    assert created.contract_address.lower() == "0x5fbdb2315678afecb367f032d93f642f64180aa3"
    assert (created.chain_id, created.success, created.block_number) == (31337, True, 101)
    assert (created.gas_used, created.gas_price) == (21000, 10**9)
    assert (called.kind, called.function, called.block_number) == ("CALL", "set(uint256)", 102)


def test_addresses_have_a_checksum_if_web3_is_there(project):
    pytest.importorskip("eth_utils")
    tx, = project(saves=_saved(ONE_CALL)).apply(SCRIPT, RPC_URL).transactions
    assert tx.contract_address == "0x5FbDB2315678afecb367f032d93F642f64180aa3"


def test_works_without_web3(project, monkeypatch):
    monkeypatch.setitem(sys.modules, "eth_utils", None)
    tx, = project(saves=_saved(ONE_CALL)).apply(SCRIPT, RPC_URL).transactions
    assert tx.contract_address == "0x5fbdb2315678afecb367f032d93f642f64180aa3"


def test_returns_what_the_script_returned(project):
    returns = {
        "amount": {"internal_type": "uint256", "value": "123456789012345678901234567890"},
        "change": {"internal_type": "int256", "value": "-5000000000000000000"},
        "ok": {"internal_type": "bool", "value": "true"},
        "late": {"internal_type": "bool", "value": "false"},
        "box": {"internal_type": "contract Box", "value": "0x5FbDB2315678afecb367f032d93F642f64180aa3"},
        "list": {"internal_type": "uint256[]", "value": "[1, 2]"},
        "0": {"internal_type": "string", "value": "7"},
    }
    result = project(saves=_saved(_run([_tx(1)], [_receipt(1)], returns))).apply(SCRIPT, RPC_URL)
    assert result.returns == {
        "amount": 123456789012345678901234567890, "change": -5 * 10**18, "ok": True, "late": False,
        "box": "0x5FbDB2315678afecb367f032d93F642f64180aa3", "list": "[1, 2]", "0": "7",
    }


def test_a_script_that_sends_nothing_does_not_return_the_run_before(project):
    assert len(project(saves=_saved(ONE_CALL)).apply(SCRIPT, RPC_URL).transactions) == 1
    result = project().apply(SCRIPT, RPC_URL)
    assert (result.transactions, result.returns) == ([], {})


def test_finds_the_run_among_other_scripts_and_chains(project):
    for script, chain in (("Boxes.s.sol", 1), ("Other.s.sol", 31337)):
        project(saves=_saved(_run([_tx(8), _tx(9)], []), script, chain)).apply(f"script/{script}", RPC_URL)
    for script in (SCRIPT, SCRIPT + ":Boxes", "Boxes"):  # forge takes all three
        tx, = project(saves=_saved(ONE_CALL)).apply(script, RPC_URL).transactions
        assert tx.hash == f"0x{1:064x}"


def test_ignores_another_script_that_finishes_at_the_same_time(project):
    other = _saved(_run([_tx(9)], [_receipt(9)]), "Other.s.sol")
    for script in (SCRIPT, SCRIPT + ":Boxes"):
        tx, = project(saves={**_saved(ONE_CALL), **other}).apply(script, RPC_URL).transactions
        assert tx.hash == f"0x{1:064x}"


def test_a_script_can_use_two_chains(project):
    both = {"deployments": [ONE_CALL, _run([_tx(2)], [_receipt(2)], chain=10)], "timestamp": 1}
    result = project(saves={"multi/Boxes.s.sol-latest/run.json": both}).apply(SCRIPT, RPC_URL)
    assert [(tx.chain_id, tx.success) for tx in result.transactions] == [(31337, True), (10, True)]


def test_finds_a_broadcast_folder_of_another_name_and_from_a_subfolder(project):
    project(broadcast="sent/by/forge", saves=_saved(ONE_CALL))
    sub = project.folder / "script"
    sub.mkdir()
    # forge starts in the subfolder, but saves in the project
    (sub / "plan.json").write_text(json.dumps({"broadcast": "sent/by/forge"}))
    assert ExecuteScript(sub)._broadcast_folder() == project.folder.resolve() / "sent/by/forge"
    assert len(ExecuteScript(project.folder).apply(SCRIPT, RPC_URL).transactions) == 1


# ─── What it raises ──────────────────────────────────────────────────────────

def test_raises_what_forge_says(project):
    exe = project(exit=1, stderr='Error: script failed: vm.envAddress: environment variable "FACTORY" not found\n')
    with pytest.raises(ScriptError, match='environment variable "FACTORY" not found') as e:
        exe.apply(SCRIPT, RPC_URL)
    assert SCRIPT in str(e.value)
    assert e.value.result.transactions == []


def test_a_script_that_fails_halfway_says_what_it_has_sent(project):
    # The second one was sent, but forge has no receipt. The third one never was.
    halfway = _run([_tx(1), _tx(2), _tx(3, sent=False)], [_receipt(1)])
    exe = project(exit=1, stderr=f"Error: Transaction Failure: 0x{2:064x}\n", saves=_saved(halfway))
    with pytest.raises(ScriptError, match="Transactions already sent: 2") as e:
        exe.apply(SCRIPT, RPC_URL)
    assert [(tx.hash[-1], tx.success) for tx in e.value.result.transactions] == [("1", True), ("2", None)]


def test_a_receipt_can_say_that_a_transaction_failed(project):
    exe = project(exit=1, saves=_saved(_run([_tx(1), _tx(2)], [_receipt(1), _receipt(2, status="0x0")])))
    with pytest.raises(ScriptError) as e:
        exe.apply(SCRIPT, RPC_URL)
    assert [tx.success for tx in e.value.result.transactions] == [True, False]


def test_a_failure_does_not_show_the_run_before(project):
    project(saves=_saved(ONE_CALL)).apply(SCRIPT, RPC_URL)
    with pytest.raises(ScriptError) as e:
        project(exit=1, stderr="Error: the previous broadcast has unfinished operations\n").apply(SCRIPT, RPC_URL)
    assert e.value.result.transactions == []
    assert "already sent" not in str(e.value)


@pytest.mark.parametrize("address, shown", [
    (RPC_URL, "https://mainnet.infura.io/..."),
    ("wss://eth.example.org?apikey=0123456789abcdef", "wss://eth.example.org/..."),
    ("https://name:0123456789abcdef@eth.example.org", "https://eth.example.org"),
    ("http://127.0.0.1:8545/", "http://127.0.0.1:8545/"),
])
def test_errors_do_not_show_api_keys(project, address, shown):
    exe = project(exit=1, stderr=f"Error: error sending request for url ({address})\n")
    with pytest.raises(ScriptError) as e:
        exe.apply(SCRIPT, "mainnet")  # a name from foundry.toml, which only forge can look up
    assert f"for url ({shown})" in str(e.value)
    assert "0123456789abcdef" not in str(e.value)


def test_the_error_survives_pickling(project):
    # Python does this to pass it on from another process
    with pytest.raises(ScriptError) as e:
        project(exit=1, stderr="Error: no\n", saves=_saved(ONE_CALL)).apply(SCRIPT, RPC_URL)
    copy = pickle.loads(pickle.dumps(e.value))
    assert (str(copy), copy.result) == (str(e.value), e.value.result)


def test_a_missing_forge_or_project_still_raises(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError):
        ExecuteScript(str(tmp_path / "nowhere")).apply(SCRIPT, RPC_URL)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(FileNotFoundError, match="forge"):
        ExecuteScript(str(tmp_path)).apply(SCRIPT, RPC_URL)


# ─── How it calls forge ──────────────────────────────────────────────────────

@pytest.mark.parametrize("verbose", [True, False])
@pytest.mark.parametrize("skip_sim", [True, False])
def test_options_never_become_empty_arguments(project, verbose, skip_sim):
    # forge takes an empty argument for a value of the script, and fails
    project().apply(SCRIPT, RPC_URL, args=[5, 7], verbose=verbose, skip_sim=skip_sim)
    called_with = json.loads((project.folder / "called_with.json").read_text())
    assert "" not in called_with
    assert called_with[:6] == ["script", SCRIPT, "5", "7", "--sig", "run(uint256,uint256)"]
    assert called_with[called_with.index("--rpc-url") + 1] == RPC_URL
    assert "--broadcast" in called_with
    assert ("--silent" in called_with) == (not verbose)
    assert ("--skip-simulation" in called_with) == skip_sim


def test_warnings_are_still_shown(project, capsys):
    project(stderr="Warning: This is a nightly build of Foundry.\n").apply(SCRIPT, RPC_URL)
    assert "nightly build" in capsys.readouterr().err


# ─── With the real forge and Anvil ───────────────────────────────────────────

BOXES = """// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.0;

interface Vm {
    function deriveKey(string calldata mnemonic, uint32 index) external pure returns (uint256);
    function startBroadcast(uint256 key) external;
    function stopBroadcast() external;
}

contract Box {
    uint256 public value;

    function set(uint256 v) external { value = v; }

    function setBefore(uint256 v, uint256 lastBlock) external {
        require(block.number <= lastBlock, "too late");
        value = v;
    }
}

contract Boxes {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    function run(uint256 v) external returns (Box box, uint256 stored) {
        vm.startBroadcast(vm.deriveKey("test test test test test test test test test test test junk", 0));
        box = new Box();
        box.set(v);
        vm.stopBroadcast();
        stored = box.value();
    }
}

contract Halfway {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    // This works when forge tries it, but the chain moves on with each transaction
    function run() external {
        uint256 current = block.number;
        vm.startBroadcast(vm.deriveKey("test test test test test test test test test test test junk", 0));
        Box box = new Box();
        box.set(1);
        box.setBefore(2, current);
        vm.stopBroadcast();
    }
}

contract Nothing {
    function run() external {}
}
"""


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """A real Foundry project, and the address of a new test chain."""
    if not (shutil.which("forge") and shutil.which("anvil")):
        pytest.skip("needs Foundry (forge and anvil)")
    folder = tmp_path_factory.mktemp("foundry")
    (folder / "foundry.toml").write_text('[profile.default]\nsolc = "0.8.28"\nevm_version = "paris"\n')
    (folder / "script").mkdir()
    (folder / "script" / "Boxes.s.sol").write_text(BOXES)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    anvil = subprocess.Popen(["anvil", "--silent", "--port", str(port)])
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        yield folder, f"http://127.0.0.1:{port}"
    finally:
        anvil.terminate()
        anvil.wait()


@pytest.mark.parametrize("verbose, skip_sim", [(True, True), (False, True), (True, False)])
def test_real_script(chain, verbose, skip_sim):
    folder, rpc_url = chain
    result = ExecuteScript(folder).apply(SCRIPT + ":Boxes", rpc_url, args=[42], verbose=verbose, skip_sim=skip_sim)

    created, called = result.transactions
    assert (created.kind, created.contract_name, created.success) == ("CREATE", "Box", True)
    assert (called.kind, called.function, called.success) == ("CALL", "set(uint256)", True)
    assert called.contract_address.lower() == created.contract_address.lower() == result.returns["box"].lower()
    assert result.returns["stored"] == 42
    assert created.chain_id == 31337
    assert called.block_number > 0 and called.gas_used > 21000 and called.gas_price > 0


def test_real_script_without_transactions(chain):
    folder, rpc_url = chain
    result = ExecuteScript(folder).apply(SCRIPT + ":Nothing", rpc_url, verbose=False)
    assert (result.transactions, result.returns) == ([], {})


def test_real_script_that_fails_before_it_sends(chain):
    folder, _ = chain
    with pytest.raises(ScriptError, match="refused") as e:
        ExecuteScript(folder).apply(SCRIPT + ":Boxes", "http://127.0.0.1:1/v3/0123456789abcdef", args=[1], verbose=False)
    assert e.value.result.transactions == []
    assert "0123456789abcdef" not in str(e.value)


def test_real_script_that_fails_halfway(chain):
    # Keep this one last: recent versions of forge refuse to run a script
    # again after this, until the failed run is finished or discarded
    folder, rpc_url = chain
    with pytest.raises(ScriptError, match="too late") as e:
        ExecuteScript(folder).apply(SCRIPT + ":Halfway", rpc_url, verbose=False)
    sent = [(tx.kind, tx.function, tx.success) for tx in e.value.result.transactions]
    assert sent == [("CREATE", None, True), ("CALL", "set(uint256)", True)]
