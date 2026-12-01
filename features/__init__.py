"""Phase 2 — Quantitative feature engine for Hyperliquid perpetual futures research.

This module calculates typed, point-in-time features from the Phase 1 infrastructure
(SQLite candles, universe snapshots). No live trading, no wallet connections, no
private keys. All features are deterministic, versioned, and documented with full
formula, inputs, lookback, and missing-data behavior.

Key guarantees:
- A feature at timestamp T uses only observations that would have been available by T.
- Missing data is never silently replaced with zero; every feature documents its
  missing-data behavior.
- Cross-sectional features always use the universe snapshot that was current at the
  relevant timestamp (never today's top-10 applied retroactively).
- Feature versions are tracked so downstream research can pin exact computation logic.

Package contents:
- models   — Typed feature models with full metadata
- engine   — Point-in-time feature computation engine
- returns  — Returns and momentum feature family
- trend    — Trend feature family
- volatility — Volatility feature family
- volume   — Volume and market-activity feature family
- funding  — Perpetual-funding feature family
- cross_sectional — Cross-sectional ranking and breadth features
- datasets — Research dataset builder with provenance

See each submodule for the full list of features, formulas, and assumptions.
"""
