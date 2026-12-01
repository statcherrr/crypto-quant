# PHASE 7: LIMITATIONS

## Known Limitations

### Data Limitations

1. **Single universe snapshot**: Only one snapshot exists (2026-11-29).
   Dynamic universe tracking requires daily collection over time.

2. **No funding data**: ALLOWED_INFO_TYPES does not include fundingHistory.
   Funding costs are not modeled.

3. **Data coverage gaps**: LIT, PUMP, XMR, ZEC have < 5000 4H bars.
   Cross-sectional momentum requires synchronized observations across symbols.

4. **No order book depth**: The simulation does not model order book depth
   or queue position. Partial fills based on actual liquidity are not
   supported.

### Execution Limitations

1. **No market impact modeling**: Large orders do not affect prices.
2. **No real-time order book dynamics**: Execution is based on bar data only.
3. **No exchange-specific rules**: Exchange-specific order types, tick sizes,
   and lot sizes are not modeled.
4. **Approximate slippage**: Slippage is a fixed basis point assumption,
   not derived from actual market microstructure.
5. **No partial fills from liquidity**: Partial fills are simulated based
   on configurable thresholds, not actual order book depth.

### Strategy Limitations

1. **Trend-following negative results**: Phase 6 showed negative returns.
   Paper trading does not fix the underlying strategy performance.
2. **Cross-sectional momentum no signals**: Insufficient data coverage.
   Paper trading will report this as a finding, not generate synthetic signals.
3. **Regime UNKNOWN**: With single snapshot, regime classification returns
   UNKNOWN. Paper trading will track UNKNOWN frequency.
4. **No parameter optimization**: Parameters are fixed from Phase 4.1.
   No optimization is performed to manufacture positive results.

### Operational Limitations

1. **No real-time data feed**: Data collection is batch-based, not streaming.
2. **No automatic recovery from all failures**: Some failures require manual
   intervention.
3. **No distributed operation**: Single-process, single-machine.
4. **No alerting infrastructure**: Alerts are logged, not sent via
   external channels.
5. **Limited monitoring**: Basic health metrics only, no advanced
   observability.

### Security Limitations

1. **Research-only**: No production trading capability.
2. **No authentication**: No user authentication or authorization.
3. **No encryption**: Local SQLite storage is not encrypted.
4. **No audit signing**: Audit records are not cryptographically signed.

### Validation Limitations

1. **Short observation period**: A few hours or days of paper trading do
   not prove strategy profitability.
2. **Simulated results**: Paper trading results are simulations, not
   actual market performance.
3. **No out-of-sample certification**: Paper trading is prospective
   observation, not certified out-of-sample validation.
4. **Limited statistical power**: Short observation periods provide
   insufficient statistical power for robust conclusions.