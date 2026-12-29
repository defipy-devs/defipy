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
# limitations under the License.

import json
import re
import subprocess
import sys
from pathlib import Path

from ...data import ScriptResult, ScriptTransaction

FORGE_CMD = 'forge'
SCRIPT_CMD = 'script'
SILENT_OPT = '--silent'
SKIP_SIM_OPT = '--skip-simulation'
SIG_OPT = '--sig'
SIG_OPT = '--sig'
RPC_OPT = '--rpc-url'
BROADCAST_OPT = '--broadcast'


class ScriptError(RuntimeError):

    """ A script, or one of its transactions, has failed.

        A script can fail halfway, and what it has sent by then stays on
        the chain. So look at .result before you run it again. Recent
        versions of forge also refuse to run it again until you finish or
        discard the failed run in a terminal (--resume or --start-fresh).

        Attributes
        ----------
        result : ScriptResult
            What the script had sent by then.
    """

    def __init__(self, message, result = None):
        super().__init__(message)
        self.result = result


class ExecuteScript():

    """ Run a Solidity script of a Foundry project, and send its transactions.

        Calls `forge script` with --broadcast, so the transactions are
        really sent. The script reads the key to sign with by itself, for
        instance from an environment variable with vm.envUint.

        Parameters
        ----------
        test_directory : str
            Path of the Foundry project.
    """

    def __init__(self, test_directory):
        self.test_directory = test_directory
        pass

    def apply(self, script_path, rpc_url, args = [], verbose = True, skip_sim = True):

        """ apply

            Run the script's run function, and wait for its transactions.

            Parameters
            ----------
            script_path : str
                Path of the script within the project, for instance
                "script/DeployPool.s.sol". If the file has more than one
                contract, add the name: "script/DeployPool.s.sol:DeployPool".
            rpc_url : str
                RPC endpoint of the chain.
            args : list, optional
                Values for run, each passed as a uint256.
            verbose : bool, optional
                Show the output of forge.
            skip_sim : bool, optional
                Skip forge's simulation on the chain. The node then
                estimates the gas.

            Returns
            -------
            ScriptResult
                The transactions, and what run returned.

            Raises
            ------
            ScriptError
                If the script or one of its transactions fails. Its .result
                has the transactions that had been sent by then.
            FileNotFoundError
                If forge isn't installed, or the project doesn't exist.
        """

        shell_cmd = self._exe_cmd(script_path, rpc_url, args=args, verbose=verbose, skip_sim=skip_sim)
        folder = self._broadcast_folder()
        before = self._saved_runs(folder, script_path)
        p = subprocess.run(shell_cmd, cwd=self.test_directory, stderr=subprocess.PIPE,
                           encoding='utf-8', errors='replace')
        result = self._read_result(before, self._saved_runs(folder, script_path))

        messages = self._hide_keys(p.stderr.strip())
        if p.returncode != 0:
            message = f'{script_path} failed (forge exit code {p.returncode})\n{messages}'.strip()
            if result.transactions:
                message += f'\nTransactions already sent: {len(result.transactions)}, see .result'
            raise ScriptError(message, result)
        if messages:
            print(messages, file=sys.stderr)
        return result

    def _hide_keys(self, messages):
        """ Cut web addresses after the host. In an RPC endpoint, the rest is often an API key,
            and errors can end up in logs, or in the context of a language model. """
        return re.sub(r'(\w+://)(?:[^\s/@]*@)?([^\s/?)"\'`]+)([/?][^\s)"\'`]+)?',
                      lambda m: m[1] + m[2] + ('/...' if m[3] else ''), messages)

    def _broadcast_folder(self):
        """ The folder where forge saves what it has sent """
        here = Path(self.test_directory).resolve()
        project = next((d for d in [here, *here.parents] if (d / 'foundry.toml').exists()), here)
        config = subprocess.run([FORGE_CMD, 'config', '--json'], cwd=self.test_directory,
                                capture_output=True, encoding='utf-8', errors='replace')
        return project / (json.loads(config.stdout)['broadcast'] if config.returncode == 0 else 'broadcast')

    def _saved_runs(self, folder, script_path):
        """ The files with the last run of the script, and when they were saved.
            There is one for each chain, and one for runs on several chains. """
        script = re.sub(r':\w+$', '', script_path)
        name = Path(script).name if script.endswith('.sol') else '*'  # forge also takes a contract's name
        files = [*folder.glob(f'{name}/*/run-latest.json'), *folder.glob(f'multi/{name}-latest/run.json')]
        return {f: f.stat().st_mtime_ns for f in files}

    def _read_result(self, before, after):
        """ Read the run that is new. If there is none, the script has sent nothing. """
        result = ScriptResult(transactions=[], returns={})
        new = [f for f, saved in after.items() if before.get(f) != saved]
        if new:
            run = json.loads(max(new, key=after.get).read_text(encoding='utf-8'))
            for part in run.get('deployments', [run]):  # one part for each chain
                receipts = {r['transactionHash']: r for r in part['receipts']}
                result.transactions += [self._read_transaction(tx, receipts.get(tx['hash'], {}), part['chain'])
                                        for tx in part['transactions'] if tx['hash']]
                result.returns.update({k: self._read_value(v) for k, v in part['returns'].items()})
        return result

    def _read_transaction(self, tx, receipt, chain_id):
        def number(key):
            return int(receipt[key], 16) if receipt.get(key) else None

        return ScriptTransaction(
            hash=tx['hash'],
            chain_id=chain_id,
            success=number('status') == 1 if receipt else None,
            kind=tx['transactionType'],
            contract_address=self._checksum(tx['contractAddress']),
            contract_name=tx['contractName'],
            function=tx['function'],
            block_number=number('blockNumber'),
            gas_used=number('gasUsed'),
            gas_price=number('effectiveGasPrice'),
        )

    def _read_value(self, returned):
        solidity_type, value = returned['internal_type'], returned['value']
        if re.fullmatch(r'u?int\d*', solidity_type):
            return int(value)
        return value == 'true' if solidity_type == 'bool' else value

    def _checksum(self, address):
        """ forge saves addresses in lower case, but web3.py only takes them with a checksum """
        try:
            from eth_utils import to_checksum_address
        except ImportError:  # it comes with web3.py, which is optional
            return address
        return to_checksum_address(address) if address else None

    def _exe_cmd(self, script_path, rpc_url, verbose = True, skip_sim = True, args = []):
        silent_cmd = [SILENT_OPT] if not verbose else []
        skip_sim_cmd = [SKIP_SIM_OPT] if skip_sim else []
        deploy_sig = [] if len(args) == 0 else [SIG_OPT]
        deploy_arg_type = [] if len(args) == 0 else ['run('+','.join('uint256' for e in args)+')']
        deploy_args = [] if len(args) == 0 else [str(e) for e in args]
    
        shell_cmd1 = [FORGE_CMD, SCRIPT_CMD, script_path]
        shell_cmd2 = deploy_args + deploy_sig + deploy_arg_type
        shell_cmd3 = [ '--ignored-error-codes', '2072', 
                    '--ignored-error-codes', '6321', 
                    '--ignored-error-codes', '5667', 
                    '--ignored-error-codes', '5574', 
                     '--ignored-error-codes', '2018']
        shell_cmd4 = [RPC_OPT, rpc_url, BROADCAST_OPT] + silent_cmd + skip_sim_cmd
        shell_cmd = shell_cmd1 + shell_cmd2 + shell_cmd3 + shell_cmd4 
        return shell_cmd