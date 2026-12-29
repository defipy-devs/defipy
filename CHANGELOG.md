# Changelog

All notable changes to DeFiPy are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Earlier releases are tracked in [git tags](https://github.com/defipy-devs/defipy/tags)
and the GitHub releases page.

---

## [2.4.0] — 2026-12-29

`ExecuteScript` reports what a script did and raises an error if it failed, and
V3 quotes of LP shares match what the pool pays. Requires `uniswappy >= 1.7.16`,
and `web3scout >= 1.0.2` in the `[chain]`, `[book]` and `[agentic]` extras, which
`pip` before 26.0 can install too. The limit on large trades in live V3 pools,
listed under 2.3.0, and the unlabeled valuation units, listed under 2.3.2, still
apply.

### Added

- **`ExecuteScript.apply`** returns a `ScriptResult`. It has the transactions that
  the script sent, each with its hash, chain, block, gas, contract, and whether it
  went through, and the values that the script's `run` function returned.

### Changed

- **`ExecuteScript.apply`** raises a `ScriptError` if the script or one of its
  transactions fails. It ignored this before, so the code after it went on as if
  the script had worked. A script can fail halfway, so the error's `.result` has
  the transactions that had been sent by then. API keys in RPC addresses don't
  appear in the error.

### Fixed

- **`ExecuteScript.apply`** works with `verbose=True`, which is the default, and
  with `skip_sim=False`. It passed an empty argument for each of them, which made
  `forge` fail with "encode length mismatch".
- **`LPQuote.get_amount_from_lp` on V3** follows the swap across ticks, so it
  quotes what the pool pays for a large part of a position too. This was a known
  issue in 2.3.2. It could quote more than the pool holds: 1,339 ETH for 90% of a
  position in a pool with 1,000 ETH.
- **`LPQuote.get_lp_from_amount` on V3** raises a `ValueError` for an amount that
  the pool can't pay. It returned a number of LP shares that didn't pay it.
- **`WithdrawSwap` on V3** works for a position with more than one deposit. It
  failed for 124 of 300 of them in one test, with "OF or UF of UINT128".
- **`Arbitrage`** no longer takes minutes to reach a price when the amount that it
  is given is tiny.

## [2.3.2] — 2026-12-28

Requires `uniswappy >= 1.7.14`. The limit on large trades in live V3 pools,
listed under 2.3.0, still applies.

### Fixed

- **`LPQuote.get_amount_from_lp`** charges the pool's fee and price impact once
  when it quotes the opposing token, which is the default. It charged them twice
  on V3, and on V2 with `include_fee=True`, so quotes were too low: 15,909
  instead of 18,976 DAI for a 10% share of a 1,000 ETH / 100,000 DAI pool.
- **Quoting all of a V3 pool's in-range liquidity** raises a clear `ValueError`
  instead of `ZeroDivisionError`.

### Known issues

- V3 quotes of LP shares can be wrong for withdrawals large enough that the swap
  crosses a tick: about 7–8% too high in one test that withdrew 60% of a position.
- **Valuation units are unlabeled.** `SimulatePriceMove` values V2/V3 positions
  in the first token and `SimulateBalancerPriceMove` in the second, so a 30% drop
  reads as +19.5% on the V2/V3 mock pools and -16.3% on the Balancer one. Results
  have no `numeraire` field, so an agent can report a gain in a crash.

## [2.3.1] — 2026-12-28

Requires `uniswappy >= 1.7.13`. The limit on large trades in live V3 pools,
listed under 2.3.0, still applies.

### Fixed

- **`WithdrawSwap` on V3** pays the requested amount when its swap crosses a
  tick. It could pay too little or too much (790 for a request of 800 in one
  test).

## [2.3.0] — 2026-12-28

Every primitive now either returns a correct result for a pool type or raises
one clear error, and live Balancer and Stableswap twins charge the pool's real
swap fee. Requires `uniswappy >= 1.7.12`, `balancerpy >= 1.2.0` and
`stableswappy >= 1.2.0`.

### Added

- **`UnsupportedPoolTypeError`**, a `ValueError`, raised by every primitive that
  doesn't support a pool type. Many crashed with `AttributeError`. The README
  has a table of what supports what.
- **`fee` on `BalancerPoolSnapshot` and `StableswapPoolSnapshot`**, as a
  fraction. `None` keeps the old defaults, 0.25% and 0.01%.
- **Tests against the on-chain contract math** for swaps and price moves on all
  four pool types, and a matrix of every primitive against every pool type.

### Fixed

- **`LiveProvider` reads the swap fee of Balancer and Stableswap pools.** Twins
  charged 0.25% and 0.01% whatever the pool's real fee was.
- **`SimulateStableswapPriceMove.new_value`** includes the price move, in units
  of the second token, as `AssessDepegRisk` does. It was about 1% off for a 2%
  move. `value_change_pct` changes with it and can now be positive.
- **`SimulateStableswapPriceMove`** raises `ValueError` for a pool that is
  already off peg, where it counted the existing depeg twice.
- **`CheckPoolHealth.total_fee0` and `total_fee1` on V2** are in token units,
  not raw 18-decimal integers. `DetectRugSignals` passes them on.
- **`AggregatePortfolio`** converts Balancer positions to the first token before
  adding them up. It added second-token values as if they were first-token.
- **V3 quotes** follow a trade across ticks and keep their precision on small
  trades. `CalculateSlippage` and `DetectMEV` were 2-3% off in a test that
  crossed a tick, and `SwapDeposit` could leave part of a large deposit out of
  the position.
- **`CalculateSlippage.price_impact_pct` on V3** is the pool's actual price move.
  It ignored tick crossings (3.7% for a real 15.3% in one test) and counted the
  fee as part of the pool's liquidity.
- **`CalculateSlippage` and `DetectMEV` on V3** work without `lwr_tick` and
  `upr_tick`, where they raised `TypeError`.
- **README and notebooks** read the RPC URL from `DEFIPY_LIVE_RPC`; they
  contained API keys.

### Known issues

- **Large trades on live V3 pools.** `LiveProvider` reads only the liquidity at
  the current price and assumes it is the same across the range. Results for
  trades that would cross ticks in the real pool, such as `CalculateSlippage`
  and `DetectMEV`, can be wrong. Small trades are not affected.
- **`WithdrawSwap` on V3** can pay out less than asked when its swap crosses a
  tick (about 1% less in one test).

## [2.2.5] — 2026-12-26

Corrects V3 withdrawals, single-token deposits and swaps when liquidity doesn't
cover the full price range, and V3 fees. V2, Balancer and Stableswap are
unaffected. Requires `uniswappy >= 1.7.11`.

### Fixed

- **`RemoveLiquidity` on V3** takes out the amount asked for on any range. On a
  9-11 range at a price of 10, asking for 10 ETH took out 0.47. Asking for a
  token that the position doesn't hold, or for more than it holds, now raises
  `ValueError` and changes nothing.
- **`SwapDeposit` on V3** works on ranges that aren't centred on the price. It
  could take in many times the amount given: 783 ETH for 10 on a 9.95-20 range.
- **`SwapDeposit` and `WithdrawSwap` on V3** return the amount deposited or
  withdrawn. On a 9-11 range they returned about ten times that amount.
- **V3 pools with positions on different ranges** trade only against the
  liquidity in range at the current price. Swaps, quotes and virtual reserves
  counted every position. `lp.get_active_liquidity()` returns the liquidity in
  range; `lp.get_liquidity()` still returns the total.
- **`EvaluateTickRanges.fee_capture_pct`** is a share of the liquidity in range,
  not of all liquidity.
- **`CheckPoolHealth.total_fee0` and `total_fee1` on V3** were 10^18 times too
  small, and so was `CompareFeeTiers.observed_fee_yield`. The totals now also
  stay the same when liquidity is added or withdrawn.
- **V3 quotes** use the pool's own fee, where they assumed 0.3% on every tier.
  This changes `LPQuote`, `CalculateSlippage`, `DetectMEV`, `SwapDeposit` and
  `WithdrawSwap` on tiers other than 0.3%.
- **Collecting V3 fees** (`lp.collect`) takes the tokens out of the pool. It
  added them.
- **`CorrectReserves`** stops after five failed attempts, where it could retry
  forever, and raises `ValueError` for a V3 price beyond the pool's liquidity.

## [2.2.4] — 2026-12-26

Corrects several results. Numbers from the primitives below will differ from
2.2.3 for V3 positions that aren't full range and for all Stableswap positions.
Requires `uniswappy >= 1.7.10`, `stableswappy >= 1.1.1` and
`balancerpy >= 1.1.1`.

### Fixed

- **V3 impermanent loss on concentrated ranges.** `AnalyzePosition`,
  `SimulatePriceMove`, `FindBreakEvenPrice`, `EvaluateTickRanges` and
  `CompareProtocols` now use the position's actual token amounts. Losses were
  far too large (a 90-110 range and a 5% fall gave about 41%, not 0.65%), and
  wrong even without a price move when the range wasn't centred on the price.
  Moves that leave the range are now covered. Full-range results are unchanged.
- **`AnalyzePosition` on V3** derives the entry price from the deposit and the
  range. It used the deposit ratio, which is the price only for full or centred
  ranges.
- **`FindBreakEvenPrice` on V3** raises `ValueError` when the pool's price is
  outside the range, where it returned meaningless prices. `upside_hedged` now
  means the fees have reached the position's own token0 at entry.
- **`EvaluateTickRanges.capital_efficiency`** was about half the true value for
  centred ranges. It is now `2 / (2 - sqrt(Pa/P) - sqrt(P/Pb))`, which also
  raises `fee_capture_pct`.
- **Stableswap impermanent loss** now follows the pool's own swap math. It was
  a third to a half too large at A=10. Many depegs that were reported as
  unreachable (`None`) now have a value, such as 2% at A=200.
- **MCP server: failed calls set `isError`.** Unknown tools or tokens,
  incompatible pools and invalid arguments came back as successful results with
  an "Error" text.
- **`Swap(Proc.SWAPIN)` on Balancer** paid out the input token and took in the
  output token. The quote was right; the reserves moved the wrong way.
- **`MaxDrop.apply`** no longer raises `AttributeError`.
- **`Swap` on Uniswap V3** applies the optional price limit, which it dropped.
- **`ImpermanentLossConfig.il_threshold`** is now documented as what
  `ImpermanentLossAgent` compares it with, the position's value in tokens. The
  comment called it a loss percentage. Behavior is unchanged.
- **`LPQuote(True, True).get_amount_from_lp` on V2** returned about 1e-13. It now
  returns the opposing token amount after the fee.
- **`BrownianModel.gen_random_walk` and `gen_normal`** no longer raise
  `AttributeError`.

## [2.2.3] — 2026-12-26

### Fixed

- **MCP server crash on fresh installs.** The `[mcp]` and `[agentic]` extras
  now require `mcp >= 1.27.0, < 2`. They previously had no upper bound, so new
  installs picked up `mcp` 2.x, which removed the `Server.list_tools()` and
  `Server.call_tool()` decorators the server uses, and
  `python/mcp/defipy_mcp_server.py` failed on startup. Existing installs can be
  repaired with `pip install 'mcp>=1.27.0,<2'`.

## [2.2.2] — 2026-06-22

A backward-compatible patch: the Uniswap V2 State Twin now carries the pool's
real LP-token `totalSupply` instead of the synthetic `√(reserve0·reserve1)` it
reconstructed before.

### Fixed

- **V2 State Twin uses the real LP `totalSupply`.** `LiveProvider` now stores
  the on-chain `totalSupply()` (18-decimal-adjusted) on `V2PoolSnapshot`, and
  `StateTwinBuilder` stamps it onto the built twin. This corrects
  `AnalyzePosition`'s absolute outputs (`current_value`, `net_pnl`,
  `fee_income`) for live V2 twins — previously every live V2 twin used
  `√(r0·r1)`, which drifts above the real supply as fees grow reserves without
  minting LP. Scale-invariant outputs (`SimulatePriceMove`,
  `CalculateSlippage`, impermanent-loss percentage) are unchanged.

### Added

- **`V2PoolSnapshot.total_supply`** — `Optional[float]`, defaulted `None`.
  Backward compatible: `MockProvider` snapshots and older wire forms leave it
  `None`, in which case the builder keeps the synthetic `√(r0·r1)` supply.

### Known gaps

- V3 twins still reconstruct supply from position math (no real-supply field
  yet) — a separate, harder problem deferred to a future release.

## [2.2.0] — 2026-06-18

The "Balancer & Stableswap LiveProvider" cycle. v2.2 extends the
LiveProvider read path from V2/V3 to Balancer V2 weighted pools and
Curve plain Stableswap pools — the same `provider.snapshot(...)` →
`StateTwinBuilder().build(...)` flow, now across all four protocol
families. Read path only: the snapshots, builders, and math were
already in place.

### Added

- **`multicall_aggregate3_args`** (`twin/_rpc.py`) — an argument-bearing
  sibling to `multicall_aggregate3`. ABI-encodes calldata args, so it
  serves `getPoolTokens(bytes32)`, `coins(uint256)`, `balances(uint256)`
  and the no-arg getters through one block-pinned `Multicall3.aggregate3`
  path. Optional `allow_failure` returns `None` in a sub-call's slot
  instead of reverting the batch (used by the Curve coin-count probe).
  The no-arg helper and the V3 read path are untouched.
- **Balancer LiveProvider** — `provider.snapshot("balancer:0xADDR")`
  builds a `BalancerPoolSnapshot` from a real Balancer V2 weighted pool.
  Two block-pinned round trips: pool `getPoolId`/`getVault`/
  `getNormalizedWeights` + timestamp, then the Vault's
  `getPoolTokens(poolId)` (balances live on the Vault, keyed by poolId).
  Normalized weights read honestly; reserves decimal-adjusted.
  2-asset weighted pools only — 3-asset raises `NotImplementedError`.
- **Stableswap LiveProvider** — `provider.snapshot("stableswap:0xADDR")`
  builds an N-coin `StableswapPoolSnapshot` (N ∈ {2, 3}) from a real
  Curve plain pool. Reads `A()` + `coins(i)`/`balances(i)` + timestamp
  in one pinned batch. Coin count comes from an optional `n_coins`
  kwarg (fast path) or an `allow_failure` `coins(0..K)` probe that
  counts the leading non-reverting run. Plain pools only (stored_rate
  = 1); `A()` not `A_precise()`.
- **N-coin `StableswapPoolSnapshot`** — the schema guard widened from
  exactly-2 to at-least-2 tokens. `_build_stableswap` was already
  N-safe. `decimals` stays scalar 18 (decimals-invariant for plain
  pools). 1-token snapshots still raise.
- **Balancer / Curve contract loaders** (`twin/_rpc.py`) —
  `load_balancer_pool_contract`, `load_balancer_vault_contract`,
  `load_curve_pool_contract` over web3scout's ABI bundle, for symmetry
  / direct calls / live debugging.

### Changed

- **web3scout pinned to `>= 1.0.0`** in the `chain` / `book` / `agentic`
  extras (1.0.0 carries the Balancer/Curve read ABIs and platform
  enums). Was `>= 0.2.0`.
- Both Balancer and Stableswap `NotImplementedError` stubs in
  `LiveProvider.snapshot()` are gone. All four protocol prefixes
  (`uniswap_v2`, `uniswap_v3`, `balancer`, `stableswap`) are
  implemented; only an unknown prefix raises `ValueError`.

### Notes

- Out of scope for v2.2 (v2.3): N-asset Balancer, rate-bearing Curve
  pools (metapools, LSD), per-token native decimals on the snapshot,
  and extending the position/risk primitives (`AnalyzeStableswapPosition`,
  `AnalyzeBalancerPosition`, `AssessDepegRisk`) beyond 2-asset.

---

## [2.1.0] — 2026-05-07

The "State Twin Completion" cycle. v2.1 makes the State Twin substrate
real — chain reads compose with every primitive in the library, the
same way `MockProvider` recipes do. The "what would happen if?" loop is
now local: pull state once, simulate forever, decide before executing.

### Added

- **V2 LiveProvider** — `provider.snapshot("uniswap_v2:0xADDR")` builds
  a `V2PoolSnapshot` from real on-chain state. Block-pinned reads,
  decimal-adjusted reserves, ERC20 metadata via web3scout's `FetchToken`.
- **V3 LiveProvider** — `provider.snapshot("uniswap_v3:0xADDR")` builds
  a `V3PoolSnapshot` with reserves, ticks, fee, tickSpacing populated
  from on-chain reads via Multicall3 (single round trip for token0,
  token1, slot0, liquidity, fee, tickSpacing, block timestamp).
  Active-liquidity only — tick bitmap walking is deferred to v2.2 or
  pairing with `AssessLiquidityDepth`. Optional `lwr_tick` / `upr_tick`
  kwargs override the full-range default for callers who want a tight
  position.
- **Multicall3 batching** for V3 reads. Hardcoded canonical Multicall3
  address (`0xcA11bde05977b3631167028862bE2a173976CA11`) — same on
  every major EVM chain. `allowFailure=False` on every sub-call: a
  failed read fails the snapshot loudly rather than producing partial
  data.
- **PoolSnapshot enrichment** — `block_number`, `timestamp`, `chain_id`
  fields added to the base `PoolSnapshot` class. Optional, default
  `None`. LiveProvider populates from chain reads; MockProvider
  snapshots stay `None` to honestly signal "synthetic, not chain
  state."
- **`LiveProvider.get_w3()`** — public method exposing the underlying
  `web3.Web3` instance. DeFiPy stays read-only by design; consumers
  needing to sign transactions reach the substrate underneath via
  `get_w3()` rather than monkey-patching internals or rebuilding their
  own `ConnectW3`. Lazy client caching: first `get_w3()` or
  `.snapshot()` call constructs the `RpcClient`; both methods share
  one connection per `LiveProvider` instance.
- **`PoolHealth` ergonomics for V3** — three additive fields populated
  by `CheckPoolHealth.apply()`: `fee_pips` (V3 fee tier in pips,
  `None` for V2), `tvl_in_token1` (symmetric to existing
  `tvl_in_token0`), `tick_current` (V3 current tick from
  `lp.slot0.tick`, `None` for V2). `RugSignalReport` gets the new
  fields transitively via its embedded `PoolHealth`.
- **`[chain]` install extra** — `pip install defipy[chain]` adds
  `web3scout` and `web3.py` for users who want LiveProvider. Core
  install (no extras) remains free of any chain or LLM dependencies.
- **`[agentic]` install extra** — composes `[chain]` and `[mcp]` for
  the canonical "Python SDK for Agentic DeFi" install. The capability
  extras keep their single-purpose semantics; `[agentic]` is a
  persona-named bundle for the full-stack install.
- **Fork-and-evaluate worked example** —
  [`python/examples/state_twin_fork_evaluate.py`](./python/examples/state_twin_fork_evaluate.py)
  demonstrates the State Twin's multi-scenario reasoning pattern.
  Pulls a V3 pool snapshot once, forks the twin N ways under price
  scenarios, runs primitives against each fork, aggregates into a
  recommendation. Walks through the pattern at
  [defipy.org/fork-evaluate/](https://defipy.org/fork-evaluate/).

### Changed

- **`LiveProvider` connection lifecycle** — connection cached on the
  instance from first use through GC, rather than reconstructed per
  snapshot. Snapshots themselves remain stateless (no caching of pool
  state or block data); the connection reuse is a pure efficiency win
  for callers making multiple snapshots from one provider.

### Notes

- v2.1 is a strict superset of v2.0 — every v2.0 primitive,
  `MockProvider` recipe, and MCP server pattern works identically.
- Tick bitmap walking deferred to v2.2. Active-liquidity primitives
  (`AnalyzePosition`, `SimulatePriceMove`, `CheckPoolHealth`,
  `CalculateSlippage`, `DetectRugSignals`) work against V3 LiveProvider
  twins.
- Balancer / Stableswap LiveProvider deferred to v2.2.
- `[chain]` extra pins `web3 < 7.0` due to `web3scout 0.2.0`'s
  reliance on `eth_utils.abi.get_abi_input_types` (web3 6 only).
  Tracking upstream as v2.2 work.
- "Result dataclasses should be complete against the notebook user's
  first attempt to read them" — the principle the `PoolHealth`
  ergonomics fix establishes for future result dataclass design.

#### Pre-release alphas

`2.1.0a1`, `2.1.0a2`, `2.1.0a3` shipped during the State Twin
Completion cycle for internal testing of Phases 1, 2, and 3a
respectively. They were not published to PyPI and are superseded by
this `2.1.0` entry.

---

## [2.0.0] — 2026-04-23

The v2.0 release makes DeFiPy's primitives **agent-ready** without coupling the
library to any specific LLM framework. Three new modules (`defipy.tools`,
`defipy.twin`, and an MCP server demo) ship on top of the 22 primitives already
present in v1.2.0. The library itself remains pure analytics — zero LLM
dependencies, zero network calls at core. See
[`doc/execution/DEFIPY_V2_SHIPPED.md`](./doc/execution/DEFIPY_V2_SHIPPED.md) for
the full retrospective.

### Added

- **`defipy.tools`** — self-describing schemas for a curated set of 10 leaf
  primitives in [Model Context Protocol](https://modelcontextprotocol.io) (MCP)
  format. `get_schemas("mcp")` returns the schema list; `TOOL_REGISTRY` exposes
  the underlying `ToolSpec` entries for programmatic use. Anthropic tool-use and
  OpenAI function-calling formats raise `NotImplementedError` with a v2.1
  message — both formats are derivable from MCP schemas with small wrappers.
- **`defipy.twin`** — the State Twin abstraction:
  - `StateTwinProvider` ABC defines the `snapshot(pool_id) → PoolSnapshot`
    contract
  - `PoolSnapshot` hierarchy (`V2PoolSnapshot`, `V3PoolSnapshot`,
    `BalancerPoolSnapshot`, `StableswapPoolSnapshot`) — protocol-discriminated
    dataclasses
  - `StateTwinBuilder` dispatches on snapshot type to construct the protocol's
    exchange object
  - `MockProvider` ships four canonical synthetic recipes: `eth_dai_v2`,
    `eth_dai_v3`, `eth_dai_balancer_50_50`, `usdc_dai_stableswap_A10`
  - `LiveProvider` stub ships with a stable constructor signature taking
    `rpc_url`; `snapshot()` raises `NotImplementedError` with a v2.1 message
- **MCP server demo** at `python/mcp/defipy_mcp_server.py` — a stdio-transport
  server exposing DeFiPy's tools to Claude Desktop, Claude Code, or any MCP
  client. Dispatches tool calls to primitives running against MockProvider-built
  twins. Per-call receipts log as single-line JSON to stderr. See
  [`python/mcp/README.md`](./python/mcp/README.md) for setup.
- **`[mcp]` install extra** — `pip install defipy[mcp]` adds the `mcp` Python
  SDK for running the MCP server demo. Not needed for library usage.
- **Test coverage** — 125 new tests (52 for `defipy.tools`, 47 for
  `defipy.twin`, 3 packaging smoke tests, 23 MCP server dispatch tests).

### Changed

- **Tagline** — `"Python SDK for DeFi Analytics and Agents"` →
  `"Python SDK for Agentic DeFi"`.
- **`setup.py` `packages=[...]`** fully enumerated. v1.2.0 was missing six
  primitive sub-packages (`comparison`, `execution`, `optimization`,
  `pool_health`, `portfolio`, `risk`) plus two `analytics.*` sub-packages; fresh
  PyPI installs of v1.2.0 were broken on import for several primitives. v2.0.0
  fixes all of it and adds a `test_packaging.py` smoke test as a continuous
  guard against future drift.
- **`install_requires`** pins bumped to match fixed sibling releases:
  - `uniswappy >= 1.7.9` (was unpinned; 1.7.9 removes an erroneous
    `import pytest` that broke non-dev installs)
  - `balancerpy >= 1.1.0` (was unpinned; 1.1.0 fixes missing
    `balancerpy.analytics.risk` sub-package)
  - `stableswappy >= 1.1.0` (was unpinned; 1.1.0 fixes missing
    `stableswappy.analytics.risk` sub-package)

### Deferred to v2.1+

Explicitly noted so expectations stay honest:

- `LiveProvider` implementation (ABC + stub ship in v2.0; on-chain snapshot
  construction is v2.1)
- `defipy.observability` module (stderr receipts are the v2.0 observability
  story; structured event sink with opt-in tracing is v2.1)
- Anthropic tool-use and OpenAI function-calling schema formats
- Planning primitives category (`PlanRebalance`, `PlanZapIn`, `PlanExit`)
- Balancer + Stableswap extensions to `FindBreakEvenPrice`, `FindBreakEvenTime`,
  `CalculateSlippage`
- `AssessLiquidityDepth` (V3 tick-walking) and `DiscoverPools`

### Unchanged from v1.2.0

- All 22 primitives ship with identical behavior. No breaking changes to
  primitive signatures, return dataclasses, or composition patterns.
- Core install (`pip install defipy`) remains dependency-free of chain libraries
  and LLM libraries. `[book]` and `[anvil]` extras unchanged.
- Legacy event-driven agents in `python/prod/agents/` preserved for *Hands-On
  AMMs with Python* chapter 9 readers. Not the go-forward architecture.

---

## [1.2.0] — 2026-04-18

Previous PyPI release. Established the primitives layer as the go-forward
architecture for agentic use. 22 primitives across 7 categories covering
position analysis, pool health, risk, execution, optimization, comparison, and
portfolio aggregation. Cross-protocol siblings (`AnalyzeBalancerPosition`,
`AnalyzeStableswapPosition`, `SimulateBalancerPriceMove`,
`SimulateStableswapPriceMove`) extend core questions across Uniswap V2/V3,
Balancer 2-asset weighted, and Curve-style Stableswap 2-asset pools.

504 tests. Full primitive catalog with LP-question mappings in
`doc/execution/DEFIMIND_TIER1_QUESTIONS.md`.

See the [v1.2.0 git tag](https://github.com/defipy-devs/defipy/releases/tag/v1.2.0)
and GitHub release notes for earlier release history.

---

[2.1.0]: https://github.com/defipy-devs/defipy/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/defipy-devs/defipy/compare/v1.2.0...v2.0.0
[1.2.0]: https://github.com/defipy-devs/defipy/releases/tag/v1.2.0
