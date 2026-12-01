# Phase 4.2.1 — Funding Feasibility Investigation

## Purpose

Investigate whether historical funding rates are obtainable via the current unauthenticated public API, and document the feasibility verdict. This is a constraint-gated investigation: the result must be honestly reported, and any future strategy phase that requires funding data must acquire it through an authorized integration outside the current read-only boundary.

## API Allowlist Check

The `HyperliquidPublicClient` enforces `ALLOWED_INFO_TYPES` frozenset:

```python
ALLOWED_INFO_TYPES = frozenset({
    "meta",
    "metaAndAssetCtxs",
    "allMids",
    "l2Book",
    "candleSnapshot",
})
```

`fundingHistory` is **not** in the allowlist. The `/info` endpoint does not expose historical funding rates.

## Feasibility Verdict

### Historical funding rates: NOT FEASIBLE via unauthenticated public API

- The `candleSnapshot` endpoint returns OHLCV candle data for a single market and interval.
- It does not return funding rates, funding timestamps, or anything resembling a funding history.
- No authenticated endpoint is constructable from the current code — there is no `private_key`, `seed`, `wallet_address`, or `api_key` anywhere in the read-only connector.
- The single `/info` POST endpoint is the only path, and its allowlist explicitly excludes funding data.

### What *is* accessible via the current API

| Endpoint | Returns |
|----------|---------|
| `metaAndAssetCtxs` | Full market metadata: 24h volume, open interest, mark price, etc. |
| `allMids` | All-market mid prices |
| `l2Book` | Top 20 L2 order book levels (spread ratio) |
| `candleSnapshot` | OHLCV candles for a specific symbol/interval (most recent 5000 per market) |
| `meta` | Minimal market list |

None of these expose funding rates or historical funding.

## What Would Be Required for Funding Data

If a future phase requires historical funding rates, the following would be needed:

1. **Authenticated API access** — Hyperliquid provides an authenticated REST API (API key + secret) at `https://api.hyperliquid.xyz`. This endpoint bundle includes `fundingHistory` or similar routes.

2. **Security review** — Any integration that accepts API keys must go through a security review, with keys stored in environment variables or a secrets manager, never in source code.

3. **Rate and quota documentation** — Authenticated endpoints have separate rate limits from the public 1200 weight/min budget.

4. **New connector methods** — `fetch_funding_history()` would be added to the connector, gated by the same allowlist machinery but for the authenticated domain.

5. **Credential storage** — The CLI would need to prompt for (or read from env) an API key/secret pair, but this is outside the Phase 4.2.1 read-only boundary.

## Recommendation

- **Do not attempt to obtain historical funding rates via the current unauthenticated API.**
- If funding is required for a future strategy phase, it must be acquired through a separately authorized authenticated integration, documented with a security review, and approved outside the current scope.
- The current Phase 4.2.1 snapshot and selection infrastructure is complete and functional without funding data. The universe is ranked by volume, open interest, and spread — all of which are available from the public info endpoint.

## Summary

| Question | Answer |
|----------|--------|
| Can historical funding rates be obtained via `POST /info`? | No. `fundingHistory` is not in `ALLOWED_INFO_TYPES`. |
| Does `candleSnapshot` return funding data? | No. It returns OHLCV candles only. |
| Is authenticated access available? | Yes, but outside the current read-only security boundary. |
| Should we add authenticated funding fetch to the connector? | No — Phase 4.2.1 scope prohibits it. Document separately for Phase 4.3 if needed. |
| Verdict | **NOT FEASIBLE** via current unauthenticated public API. |

## Revision History

| Version | Date | Change |
|---------|------|--------|
| 0.1.0 | 2026-11-30 | Initial specification. |
