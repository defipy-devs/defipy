from setuptools import setup

with open('README.md') as f:
    long_description = f.read()

setup(name='DeFiPy',
      # 2.4.0: ExecuteScript raises ScriptError if a script fails, and returns
      # its transactions. V3 quotes of LP shares follow the swap across ticks;
      # requires uniswappy >= 1.7.16, and web3scout >= 1.0.2 in the extras.
      # 2.3.2: LPQuote charges the fee and price impact once when quoting LP
      # shares; requires uniswappy >= 1.7.14.
      # 2.3.1: WithdrawSwap on V3 pays the requested amount across ticks;
      # requires uniswappy >= 1.7.13.
      # 2.3.0: one clear error for unsupported pool types; live Balancer and
      # Stableswap twins charge the pool's own swap fee. Requires
      # uniswappy >= 1.7.12, balancerpy >= 1.2.0 and stableswappy >= 1.2.0.
      # 2.2.5: correct V3 withdrawals and deposits on concentrated ranges;
      #        requires uniswappy >= 1.7.11.
      # 2.2.4: correct V3 and Stableswap impermanent loss, V3 capital
      # efficiency, and isError on failed MCP calls. Needs the companion
      # releases pinned below, which carry most of the fixes.
      # 2.2.3: cap the mcp SDK at <2 in the [mcp] and [agentic] extras. mcp
      # 2.x dropped the low-level Server decorators the MCP server uses, so
      # a fresh install crashed on startup.
      # 2.2.2: V2 State Twin carries the pool's real LP totalSupply (was the
      # synthetic √(reserve0·reserve1)), correcting AnalyzePosition's absolute
      # outputs for live V2 twins. Backward compatible: V2PoolSnapshot
      # .total_supply is optional (None → synthetic fallback). V3 real-supply
      # remains a known gap.
      # 2.2.1: CheckPoolHealth reports LP-concentration and swap metrics
      # as null for live single-block snapshots (reconstruction artifacts,
      # not chain facts — a state read can't recover LP holders or swap
      # history), fixing DetectRugSignals false-positive "high" verdicts on
      # healthy live pools.
      # 2.2.0: Balancer & Stableswap LiveProvider. Arg-bearing Multicall3
      # helper (multicall_aggregate3_args), Balancer V2 weighted-pool
      # reads (2-asset), Curve plain-pool reads (N-coin, with coin-count
      # probe), N>=2 StableswapPoolSnapshot. web3scout pinned to >=1.0.0
      # for the Balancer/Curve read ABIs. The LiveProvider read path now
      # covers V2, V3, Balancer, and Stableswap. Phases 1-3 of
      # DEFIPY_V2_2_LIVEPROVIDER_SPEC.md all shipped.
      version='2.4.0',
      description='Python SDK for Agentic DeFi',
      long_description=long_description,
      long_description_content_type="text/markdown",
      url='http://github.com/defipy-devs/defipy',
      author = "icmoore",
      author_email = "defipy.devs@gmail.com",
      license="Apache-2.0",
      package_dir = {"defipy": "python/prod"},
      packages=[
          'defipy',
          'defipy.agents',
          'defipy.agents.config',
          'defipy.agents.data',
          'defipy.analytics.risk',
          'defipy.analytics.simulate',
          'defipy.erc',
          'defipy.math.basic',
          'defipy.math.interest',
          'defipy.math.interest.ips',
          'defipy.math.interest.ips.aggregate',
          'defipy.math.model',
          'defipy.math.risk',
          'defipy.primitives',
          'defipy.primitives.comparison',
          'defipy.primitives.execution',
          'defipy.primitives.optimization',
          'defipy.primitives.pool_health',
          'defipy.primitives.portfolio',
          'defipy.primitives.position',
          'defipy.primitives.risk',
          'defipy.process',
          'defipy.process.burn',
          'defipy.process.deposit',
          'defipy.process.join',
          'defipy.process.liquidity',
          'defipy.process.mint',
          'defipy.process.swap',
          'defipy.tools',
          'defipy.twin',
          'defipy.utils.client',
          'defipy.utils.client.contract',
          'defipy.utils.data',
          'defipy.utils.interfaces',
          'defipy.utils.tools',
          'defipy.utils.tools.v3',
      ],
      install_requires=[
          # Math & numerics
          'scipy >= 1.7.3',
          'numpy >= 1.21',
          'gmpy2 >= 2.1',
          # Data & config
          'pandas >= 1.3',
          'pydantic >= 2.11.0',
          'attrs >= 21.0',
          # Terminal & viz
          'termcolor >= 2.4.0',
          'bokeh >= 3.3',
          # DeFiPy protocol packages
          'uniswappy >= 1.7.16',
          'balancerpy >= 1.2.0',
          'stableswappy >= 1.2.0',
      ],
      extras_require={
          # [chain]: canonical name for chain-reading optional deps.
          # Pulled in by `pip install defipy[chain]` for users who want
          # LiveProvider (v2.1+ chain reads). web3scout supplies
          # ABILoad + FetchToken + ConnectW3, used internally by the
          # twin's _rpc.py module per D1 of STATE_TWIN_PHASE_1_EXPANDED.md.
          # web3 declared explicitly to make intent visible (it's a
          # transitive dep via web3scout).
          'chain': ['web3scout >= 1.0.2', 'web3 >= 6.0, < 7.0'],
          # [book]: for readers of 'Hands-On AMMs with Python'.
          #   - web3scout powers the chapter 9 agent examples.
          #   - web3 is needed by ExecuteScript and UniswapScriptHelper,
          #     which some chapters use against a local Anvil node.
          # Same packages as [chain] — kept separate because the intent
          # differs (textbook chapters vs production live-state reads).
          'book': ['web3scout >= 1.0.2', 'web3 >= 6.0, < 7.0'],
          # [anvil]: for users running ExecuteScript or UniswapScriptHelper
          # against a local Anvil node WITHOUT needing web3scout's chain
          # event monitoring stack. Lighter install than [book] / [chain].
          'anvil': ['web3 >= 6.0, < 7.0'],
          # [mcp]: for the MCP server demo at python/mcp/defipy_mcp_server.py.
          # Only needed by users connecting DeFiPy to Claude Desktop or
          # Claude Code. Not required for library usage. mcp-1.27.0 was
          # the current release at v2.0 time of writing. Capped below 2:
          # mcp 2.x removed Server.list_tools() / Server.call_tool(), which
          # the server registers its handlers with. Keep in sync with
          # [agentic] below.
          'mcp': ['mcp >= 1.27.0, < 2'],
          # [agentic]: full agentic-DeFi stack — chain reads + MCP server.
          # Composes [chain] and [mcp] for users building LLM-driven
          # systems against live chain state. The canonical install for
          # the "Python SDK for Agentic DeFi" use case. Equivalent to
          # `pip install defipy[chain,mcp]` but spelled with intent.
          'agentic': ['web3scout >= 1.0.2', 'web3 >= 6.0, < 7.0', 'mcp >= 1.27.0, < 2'],
      },
      zip_safe=False)
