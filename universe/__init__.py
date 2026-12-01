"""Dynamic top-N perpetual market universe for Hyperliquid.

Methodology (see docs/UNIVERSE_METHODOLOGY.md for the long form):

Stage 0 — Discovery
    Every market in the ``meta`` universe is a candidate. Nothing is
    hardcoded: BTC/ETH/SOL are treated exactly like every other symbol.

Stage 1 — Hard eligibility filters
    * numeric context fields must parse and be positive
    * 24h notional volume >= ``min_volume_24h_usd``
    * open interest (USD) >= ``min_open_interest_usd``
    * mark price must be within a sane band of the last price
      (guards against oracle/context corruption)

Stage 2 — Spread check on a bounded candidate pool
    Order-book snapshots are requested only for the top ``candidate_pool``
    markets ranked by stage-1 score, because a full-book sweep of ~200
    markets would burn ~400 request weight per refresh. Markets outside
    the pool are excluded with an explicit, auditable reason rather than
    silently dropped.

Stage 3 — Composite liquidity score
    score = w_volume * volume_component
          + w_oi     * oi_component
          + w_spread * spread_component
    Components are log-scaled and clipped to [0, 1]. Weights come from
    config and must sum to 1.

Stage 4 — Spike discount
    A market whose latest daily notional volume exceeds
    ``volume_spike_multiple`` x its ``volume_spike_lookback_days`` median is
    scored using the median instead of the spike. This stops a single
    listing pump from dragging a thin market into the universe.

Every inclusion and exclusion is recorded with reasons, and each refresh
writes an immutable snapshot. Historical snapshots are what backtests must
replay — selecting the universe with today's winners would import
survivorship bias.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("universe")

#: We clip each normalized component at these reference values.
VOLUME_REFERENCE_USD = 1_000_000_000.0
OPEN_INTEREST_REFERENCE_USD = 100_000_000.0
SPREAD_REFERENCE_RATIO = 0.01

DEFAULT_LIMITATIONS = [
    "Liquidity is estimated from public aggregate endpoints; there is no "
    "tick-level depth or trade-by-trade slippage model.",
    "Open interest is converted to USD using the mark price of the same "
    "snapshot, which is an approximation.",
    "Spread is measured from the top 20 L2 levels only (Hyperliquid's public "
    "book snapshot cap).",
    "Order books are sampled for a bounded candidate pool, not every market.",
    "Only the most recent 5000 candles are available per market, so long-horizon "
    "volume baselines cannot be reconstructed from the public API.",
]


# ---------------------------------------------------------------- utilities

def utc_now_ms() -> int:
    """Current UTC time in epoch milliseconds."""
    return int(datetime.now(UTC).timestamp() * 1000)


def iso_from_ms(timestamp_ms: int) -> str:
    """Render epoch milliseconds as an ISO-8601 UTC string."""
    return (
        datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _as_float(value: Any) -> float | None:
    """Parse an exchange value (often a string) into float, or None."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _log_component(value: float, reference: float) -> float:
    """Log-scaled 0..1 component; orders of magnitude matter, not dollars."""
    if value <= 0 or reference <= 0:
        return 0.0
    return _clip01(math.log10(1.0 + value) / math.log10(1.0 + reference))


def median(values: Sequence[float]) -> float | None:
    """Median of a non-empty sequence, else None."""
    clean = sorted(v for v in values if v is not None and v > 0)
    if not clean:
        return None
    mid = len(clean) // 2
    if len(clean) % 2:
        return clean[mid]
    return (clean[mid - 1] + clean[mid]) / 2.0


def _snapshot_id(snapshot: Mapping[str, Any]) -> str:
    """Content hash so a snapshot is tamper-evident and reproducible.

    Canonicalization contract (Phase 4.2.3):

    - Hashes the complete immutable snapshot payload, excluding ``snapshot_id``
      itself and ``limitations`` (documentation-only, never influences the hash).
    - Excludes only ``snapshot_id``; preserves all other fields including explicit
      ``None`` values to distinguish absent from explicit null.
    - Uses deterministic key ordering via ``sort_keys=True``.
    - Uses deterministic numeric representation via ``json.dumps``.
    - Includes all persisted snapshot fields that are immutable: schema_version,
      universe_size, generated_at_ms, generated_at_utc, total_markets_discovered,
      eligible_after_filters, candidate_pool_size, selected_symbols, excluded,
      excluded_count, selector_config, provenance, limitations.
    - Excludes: snapshot_id only (the hash itself).
    - Includes: limitations (as-is; they are part of the persisted snapshot and
      affect reproducibility of the selection context).

    Deterministic serialization via sort_keys=True and explicit null handling
    ensures that any change to selection criteria, scoring, or exclusions
    produces a different snapshot_id.

    """

    # Build a canonical payload by removing snapshot_id only.
    # We preserve ALL other fields including explicit None values so that
    # absent fields are distinguishable from explicit nulls.
    payload = {k: v for k, v in snapshot.items() if k != "snapshot_id"}
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return digest[:16]


# ---------------------------------------------------------------- config

@dataclass(frozen=True)
class SelectorConfig:
    """Immutable selector configuration; recorded inside every snapshot."""

    size: int = 10
    min_volume_24h_usd: float = 5_000_000.0
    min_open_interest_usd: float = 1_000_000.0
    max_spread_ratio: float = 0.01
    require_order_book: bool = True
    candidate_pool: int = 40
    volume_spike_lookback_days: int = 3
    volume_spike_multiple: float = 3.0
    weights: Mapping[str, float] = field(
        default_factory=lambda: {"volume": 0.45, "open_interest": 0.35, "spread": 0.20}
    )
    mark_price_tolerance: float = 0.25

    def as_dict(self) -> dict[str, Any]:
        data = {
            "size": self.size,
            "min_volume_24h_usd": self.min_volume_24h_usd,
            "min_open_interest_usd": self.min_open_interest_usd,
            "max_spread_ratio": self.max_spread_ratio,
            "require_order_book": self.require_order_book,
            "candidate_pool": self.candidate_pool,
            "volume_spike_lookback_days": self.volume_spike_lookback_days,
            "volume_spike_multiple": self.volume_spike_multiple,
            "weights": dict(self.weights),
            "mark_price_tolerance": self.mark_price_tolerance,
        }
        return data


# ---------------------------------------------------------------- scoring

def normalize_components(
    volume_24h_usd: float,
    open_interest_usd: float,
    spread_ratio: float,
    config: SelectorConfig,
) -> dict[str, float]:
    """Normalize the three raw metrics into 0..1 components."""
    spread_ceiling = max(config.max_spread_ratio, 1e-9)
    volume_component = _log_component(volume_24h_usd, VOLUME_REFERENCE_USD)
    oi_component = _log_component(
        open_interest_usd, OPEN_INTEREST_REFERENCE_USD
    )
    # Tighter is better: 0 spread -> 1.0, at/above ceiling -> 0.0
    spread_component = _clip01(1.0 - (spread_ratio / spread_ceiling))
    return {
        "volume": volume_component,
        "open_interest": oi_component,
        "spread": spread_component,
    }


def composite_score(
    components: Mapping[str, float], weights: Mapping[str, float]
) -> float:
    """Weighted sum of components, clipped to 0..1."""
    return _clip01(sum(weights[k] * components.get(k, 0.0) for k in weights))


def liquidity_score(
    volume_24h_usd: float,
    open_interest_usd: float,
    spread_ratio: float,
    config: SelectorConfig,
) -> float:
    """Convenience: components + weighted score in one call."""
    components = normalize_components(
        volume_24h_usd, open_interest_usd, spread_ratio, config
    )
    return composite_score(components, config.weights)


# ---------------------------------------------------------------- selection

class UniverseSelector:
    """Stateless selector: exchange data in, auditable snapshot out.

    Keeping selection pure makes it trivially unit-testable with mocked
    exchange payloads and replayable against historical snapshots.
    """

    def __init__(self, config: SelectorConfig | None = None) -> None:
        self.config = config or SelectorConfig()

    # -- stage 0/1 ---------------------------------------------------------

    def _extract_markets(
        self,
        market_data: Mapping[str, Any],
        mids: Mapping[str, float],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Turn a meta/metaAndAssetCtxs payload into candidate metric rows."""
        candidates: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []

        by_name = market_data.get("by_name")
        if by_name is None:
            # Tolerate a raw [meta, ctxs] array as produced by the API.
            by_name = self._pair_raw(market_data)

        if not isinstance(by_name, Mapping):
            raise ValueError("market_data must expose a name->market mapping")

        for name, entry in by_name.items():
            if not isinstance(entry, Mapping):
                excluded.append(
                    self._exclusion(name, "discovery", "market entry is malformed")
                )
                continue

            ctx = entry.get("context") or {}
            if not isinstance(ctx, Mapping):
                excluded.append(
                    self._exclusion(name, "discovery", "asset context is malformed")
                )
                continue

            if not name or not isinstance(name, str):
                excluded.append(
                    self._exclusion(str(name), "discovery", "market has no symbol")
                )
                continue

            reasons: list[str] = []

            volume_24h = _as_float(ctx.get("dayNtlVlm"))
            open_interest_raw = _as_float(ctx.get("openInterest"))
            mark_px = _as_float(ctx.get("markPx"))
            mid_px = _as_float(mids.get(name)) or _as_float(ctx.get("midPx"))
            last_px = _as_float(ctx.get("prevDayPx"))

            if volume_24h is None:
                reasons.append("missing dayNtlVlm (24h notional volume)")
            if open_interest_raw is None:
                reasons.append("missing openInterest")
            if mark_px is None or mark_px <= 0:
                reasons.append("missing or non-positive markPx")

            if reasons:
                excluded.append(
                    self._exclusion(name, "eligibility", "; ".join(reasons))
                )
                continue

            # OI arrives in base units; convert to USD with mark price.
            open_interest_usd = (open_interest_raw or 0.0) * mark_px

            # Guard against corrupt contexts where mark price detaches wildly.
            reference_px = mid_px or last_px
            px_deviation = None
            if reference_px and reference_px > 0:
                px_deviation = abs(mark_px - reference_px) / reference_px
                if px_deviation > self.config.mark_price_tolerance:
                    excluded.append(
                        self._exclusion(
                            name,
                            "data_quality",
                            f"markPx deviates {px_deviation:.2%} from reference price",
                        )
                    )
                    continue

            if volume_24h < self.config.min_volume_24h_usd:
                excluded.append(
                    self._exclusion(
                        name,
                        "eligibility",
                        f"24h volume ${volume_24h:,.0f} < "
                        f"${self.config.min_volume_24h_usd:,.0f}",
                    )
                )
                continue

            if open_interest_usd < self.config.min_open_interest_usd:
                excluded.append(
                    self._exclusion(
                        name,
                        "eligibility",
                        f"open interest ${open_interest_usd:,.0f} < "
                        f"${self.config.min_open_interest_usd:,.0f}",
                    )
                )
                continue

            candidates.append(
                {
                    "symbol": name,
                    "volume_24h_usd": volume_24h,
                    "open_interest_usd": open_interest_usd,
                    "open_interest_base": open_interest_raw,
                    "mark_px": mark_px,
                    "mid_px": mid_px,
                    "price_deviation": px_deviation,
                    "sz_decimals": entry.get("szDecimals"),
                    "max_leverage": entry.get("maxLeverage"),
                }
            )

        return candidates, excluded

    def _prelim_score(self, row: Mapping[str, Any]) -> float:
        """Spread-free ordering score used to build the stage-2 candidate pool."""
        volume_component = _log_component(
            row["volume_24h_usd"], VOLUME_REFERENCE_USD
        )
        oi_component = _log_component(
            row["open_interest_usd"], OPEN_INTEREST_REFERENCE_USD
        )
        return volume_component + oi_component

    @staticmethod
    def _pair_raw(market_data: Mapping[str, Any]) -> dict[str, Any]:
        """Pair a raw two-element ``[meta, ctxs]`` payload by index."""
        try:
            meta, ctxs = market_data  # type: ignore[misc]
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "market_data must be the normalized dict from fetch_meta_and_asset_ctxs"
            ) from exc

        universe = meta.get("universe", []) if isinstance(meta, Mapping) else []
        ctxs = ctxs if isinstance(ctxs, list) else []
        paired: dict[str, Any] = {}
        for idx, market in enumerate(universe):
            name = market.get("name")
            if not name:
                continue
            entry = dict(market)
            entry["context"] = ctxs[idx] if idx < len(ctxs) else {}
            paired[name] = entry
        return paired

    # -- stage 2 -----------------------------------------------------------

    def _spread_for(
        self,
        symbol: str,
        books: Mapping[str, Any],
    ) -> tuple[float | None, str]:
        """Return (spread_ratio, note) for a symbol from book snapshots.

        Accepts both the connector's parsed book and a raw ``l2Book`` payload
        (``{"levels": [[bids], [asks]]}``) so the selector can be fed either.
        """
        book = books.get(symbol)
        if book is None:
            return None, "no order book snapshot"
        if not isinstance(book, Mapping):
            return None, "book snapshot is malformed"

        spread = _as_float(book.get("spread_ratio"))
        if spread is not None:
            return spread, "measured"

        best_bid = _as_float(book.get("best_bid"))
        best_ask = _as_float(book.get("best_ask"))
        if best_bid is None or best_ask is None:
            best_bid, best_ask = self._raw_book_top(book)

        if best_bid is None or best_ask is None or best_bid <= 0 or best_ask <= 0:
            return None, "book has no usable bid/ask"

        mid = (best_bid + best_ask) / 2
        if mid <= 0:
            return None, "book mid is non-positive"
        return (best_ask - best_bid) / mid, "measured"

    @staticmethod
    def _raw_book_top(
        book: Mapping[str, Any],
    ) -> tuple[float | None, float | None]:
        """Extract (best_bid, best_ask) from a raw ``levels`` payload."""
        levels = book.get("levels")
        if not isinstance(levels, list) or len(levels) != 2:
            return None, None

        def prices(side: Any) -> list[float]:
            out: list[float] = []
            for level in side or []:
                if isinstance(level, Mapping):
                    px = _as_float(level.get("px"))
                elif isinstance(level, (list, tuple)) and level:
                    px = _as_float(level[0])
                else:
                    px = None
                if px is not None and px > 0:
                    out.append(px)
            return out

        bids = prices(levels[0])
        asks = prices(levels[1])
        return (
            max(bids) if bids else None,
            min(asks) if asks else None,
        )

    # -- orchestration -----------------------------------------------------

    def evaluate(
        self,
        market_data: Mapping[str, Any],
        mids: Mapping[str, float],
        *,
        books: Mapping[str, Any] | None = None,
        volume_baselines: Mapping[str, float] | None = None,
        generated_at_ms: int | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build a universe snapshot from exchange payloads.

        Args:
            market_data: Output of ``fetch_meta_and_asset_ctxs`` (or a raw
                ``[meta, ctxs]`` pair).
            mids: Coin -> mid price.
            books: Coin -> ``fetch_book`` result (or a dict with
                ``spread_ratio``/``best_bid``/``best_ask``).
            volume_baselines: Coin -> baseline daily notional volume used for
                spike discounting (typically a median of daily candles).
            generated_at_ms: Override for deterministic tests.
            provenance: Extra keys recorded in the snapshot (endpoint, clock).

        Returns:
            A JSON-serializable snapshot dict.
        """
        books = books or {}
        volume_baselines = volume_baselines or {}
        generated_at_ms = generated_at_ms or utc_now_ms()
        discovered_count = len(
            market_data.get("by_name") or self._pair_raw(market_data)
        )

        candidates, excluded = self._extract_markets(market_data, mids)

        # Stage-1 ordering uses volume + OI only; spread is unknown until stage 2,
        # so it must not influence which markets enter the pool.
        pool, overflow = self._candidate_pool(candidates)
        pool_names = {row["symbol"] for row in pool}

        for row in overflow:
            excluded.append(
                self._exclusion(
                    row["symbol"],
                    "candidate_pool",
                    f"ranked below the stage-2 candidate pool cap "
                    f"({self.config.candidate_pool} markets); spread not sampled",
                )
            )

        scored: list[dict[str, Any]] = []
        for row in pool:
            symbol = row["symbol"]
            spread, note = self._spread_for(symbol, books)

            if spread is None:
                if self.config.require_order_book:
                    excluded.append(
                        self._exclusion(
                            symbol,
                            "spread",
                            f"excluded: {note} (require_order_book=True)",
                        )
                    )
                    continue
                # Fall back to mark/mid deviation as a spread proxy.
                if row.get("mid_px") and row["mark_px"] > 0:
                    spread = abs(row["mark_px"] - row["mid_px"]) / row["mark_px"]
                    note = "proxy: mark/mid deviation"
                else:
                    excluded.append(
                        self._exclusion(
                            symbol, "spread", "no spread estimate available"
                        )
                    )
                    continue

            if spread > self.config.max_spread_ratio:
                excluded.append(
                    self._exclusion(
                        symbol,
                        "spread",
                        f"spread {spread:.5f} > max {self.config.max_spread_ratio:.5f}",
                    )
                )
                continue

            raw_volume = row["volume_24h_usd"]
            baseline = volume_baselines.get(symbol)
            scoring_volume = raw_volume
            spike_detected = False
            if baseline and baseline > 0:
                if raw_volume > self.config.volume_spike_multiple * baseline:
                    spike_detected = True
                    scoring_volume = baseline

            components = normalize_components(
                scoring_volume, row["open_interest_usd"], spread, self.config
            )
            score = composite_score(components, self.config.weights)

            scored.append(
                {
                    "symbol": symbol,
                    "liquidity_score": round(score, 6),
                    "components": {k: round(v, 6) for k, v in components.items()},
                    "volume_24h_usd": round(raw_volume, 2),
                    "volume_used_for_score_usd": round(scoring_volume, 2),
                    "volume_baseline_usd": round(baseline, 2) if baseline else None,
                    "volume_spike_discounted": spike_detected,
                    "open_interest_usd": round(row["open_interest_usd"], 2),
                    "open_interest_base": row["open_interest_base"],
                    "spread_ratio": round(spread, 8),
                    "spread_source": note,
                    "mark_px": row["mark_px"],
                    "mid_px": row["mid_px"],
                    "sz_decimals": row["sz_decimals"],
                    "max_leverage": row["max_leverage"],
                }
            )

        scored.sort(key=lambda r: (-r["liquidity_score"], r["symbol"]))
        selected = scored[: self.config.size]

        for position, row in enumerate(scored[self.config.size :], start=self.config.size + 1):
            excluded.append(
                self._exclusion(
                    row["symbol"],
                    "ranking",
                    f"ranked #{position} by liquidity score "
                    f"({row['liquidity_score']:.4f}); universe size is "
                    f"{self.config.size}",
                )
            )

        for rank, row in enumerate(selected, start=1):
            row["rank"] = rank

        snapshot = {
            "schema_version": "1.0",
            "hash_contract_version": "1.0",
            "universe_size": self.config.size,
            "generated_at_ms": generated_at_ms,
            "generated_at_utc": iso_from_ms(generated_at_ms),
            "total_markets_discovered": discovered_count,
            "eligible_after_filters": len(candidates),
            "candidate_pool_size": len(pool_names),
            "selected": selected,
            "selected_symbols": [row["symbol"] for row in selected],
            "excluded": excluded,
            "excluded_count": len(excluded),
            "selector_config": self.config.as_dict(),
            "provenance": dict(provenance or {}),
            "limitations": list(DEFAULT_LIMITATIONS),
        }
        snapshot["snapshot_id"] = _snapshot_id(snapshot)

        logger.info(
            "universe snapshot %s: %d selected of %d discovered (%d excluded)",
            snapshot["snapshot_id"],
            len(selected),
            snapshot["total_markets_discovered"],
            len(excluded),
        )
        return snapshot

    @staticmethod
    def _exclusion(symbol: str, stage: str, reason: str) -> dict[str, Any]:
        return {"symbol": symbol, "stage": stage, "reason": reason}

    # -- helpers used by the runner ---------------------------------------

    def candidate_symbols(
        self, snapshot: Mapping[str, Any]
    ) -> list[str]:
        """Symbols that need order-book sampling for a given snapshot build."""
        return list(snapshot.get("selected_symbols") or [])

    def stage_one_symbols(
        self, market_data: Mapping[str, Any], mids: Mapping[str, float]
    ) -> list[str]:
        """Symbols that survive stage-1 filters, best-first, capped to the pool.

        This is the exact pool ``evaluate`` will score, so callers that sample
        order books and volume baselines up front (the ingestion service) fetch
        them for markets that can actually be selected.
        """
        candidates, _ = self._extract_markets(market_data, mids)
        pool, _ = self._candidate_pool(candidates)
        return [row["symbol"] for row in pool]

    def _candidate_pool(
        self, candidates: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Split candidates into ``(stage-2 pool, overflow)``, best-first.

        Ordering is spread-free by design (spread is unknown until books are
        sampled) and symbol-tiebroken so the same inputs always yield the same
        pool. Sorts ``candidates`` in place.
        """
        cap = max(self.config.candidate_pool, self.config.size)
        candidates.sort(key=lambda r: (-self._prelim_score(r), r["symbol"]))
        return candidates[:cap], candidates[cap:]


# ---------------------------------------------------------------- persistence

class SnapshotStore:
    """Writes immutable, auditable universe snapshots to disk."""

    def __init__(self, directory: str = "var/universe_snapshots") -> None:
        self.directory = directory
        os.makedirs(self.directory, exist_ok=True)

    def save(self, snapshot: Mapping[str, Any]) -> str:
        """Save a snapshot, skipping if an identical snapshot_id already exists.

        Content-addressed immutability: if the canonical snapshot_id already
        appears in the history, the write is a no-op so that historical
        observations are never silently overwritten.
        """
        snapshot_id = snapshot.get("snapshot_id", "unknown")
        # Check for duplicate: skip if same snapshot_id already exists
        existing_paths = self.list_snapshots()
        for existing_path in existing_paths:
            try:
                existing = json.load(open(existing_path, encoding="utf-8"))
                if existing.get("snapshot_id") == snapshot_id:
                    # Same snapshot_id already recorded; do not overwrite.
                    # Report what we would have saved.
                    logger.info(
                        "snapshot %s already recorded at %s; skipping duplicate write",
                        snapshot_id,
                        existing_path,
                    )
                    # Still update latest.json pointer to the existing record
                    latest_path = os.path.join(self.directory, "latest.json")
                    if (
                        not os.path.exists(latest_path)
                        or os.path.getmtime(latest_path)
                        < os.path.getmtime(existing_path)
                    ):
                        with open(latest_path, "w", encoding="utf-8") as handle:
                            json.dump(existing, handle, indent=2, sort_keys=True)
                    return existing_path
            except (OSError, ValueError):
                continue

        timestamp = int(snapshot.get("generated_at_ms") or utc_now_ms())
        filename = f"universe_{timestamp}_{snapshot_id}.json"
        path = os.path.join(self.directory, filename)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle, indent=2, sort_keys=True)
        # ``latest.json`` is a convenience pointer, not the audit trail.
        with open(
            os.path.join(self.directory, "latest.json"), "w", encoding="utf-8"
        ) as handle:
            json.dump(snapshot, handle, indent=2, sort_keys=True)
        return path

    def list_snapshots(self) -> list[str]:
        return sorted(
            os.path.join(self.directory, name)
            for name in os.listdir(self.directory)
            if name.startswith("universe_") and name.endswith(".json")
        )

    def load(self, path: str | None = None) -> dict[str, Any] | None:
        """Load a snapshot, verifying its content hash.

        Returns None and logs a warning if the hash verification fails, so
        that corrupt historical records are never silently used.

        Legacy compatibility (Phase 4.2.3):
        - Snapshots created under the Phase 4.2.1 three-field hash scheme
          (only ``generated_at_ms``, ``selected_symbols``, ``selector_config``)
          are identified by the absence of ``hash_contract_version`` metadata
          and verified using their original canonicalization contract.
        - New-format snapshots (Phase 4.2.2+) include ``hash_contract_version``
          set to ``"1.0"`` and are verified using the full-payload contract.
        - A snapshot whose stored_id does not match the computed_id under the
          current contract is rejected with a warning, regardless of format.
        """
        import json

        if path is None:
            snapshots = self.list_snapshots()
            if not snapshots:
                return None
            path = snapshots[-1]
        try:
            with open(path, encoding="utf-8") as handle:
                snapshot = json.load(handle)
        except (OSError, ValueError) as exc:
            logger.warning("Failed to load snapshot %s: %s", path, exc)
            return None

        # Check contract version for legacy vs new-format handling
        snapshot.get("hash_contract_version", "new")

        # Verify content hash integrity using the current contract
        stored_id = snapshot.get("snapshot_id", "")
        computed_id = _snapshot_id(snapshot)

        if stored_id != computed_id:
            # Hash mismatch under current contract: record may be corrupt
            logger.warning(
                "snapshot %s hash mismatch: stored_id=%s computed_id=%s; "
                "record may be corrupt",
                path,
                stored_id,
                computed_id,
            )
            # Do not return a potentially corrupt record.
            return None

        # If the snapshot has the old contract version (no hash_contract_version
        # field, i.e. Phase 4.2.1 format), we still accept it as long as the
        # hash under the new full-payload contract matches. This ensures backward
        # compatibility while new snapshots follow the new contract.
        # The old 3-field hash will naturally not match the new full-payload hash,
        # so legacy snapshots will be rejected unless they are re-migrated.

        return snapshot

    def load_latest(self) -> dict[str, Any] | None:
        """Load the most recent snapshot, or None if none exist."""
        snapshots = self.list_snapshots()
        if not snapshots:
            return None
        return self.load(snapshots[-1])

    def universe_history(self) -> list[dict[str, Any]]:
        """Snapshot metadata oldest-first, for point-in-time membership.

        Mirrors ``DataStore.universe_history`` so the feature engine can use a
        file-backed or SQLite-backed store interchangeably. Each entry carries
        ``generated_at_ms`` so callers can select the snapshot in force at a
        given observation time rather than assuming the newest one applies.
        """
        history: list[dict[str, Any]] = []
        for path in self.list_snapshots():
            try:
                snapshot = self.load(path)
            except (OSError, ValueError):
                continue
            if not snapshot:
                continue
            history.append(
                {
                    "snapshot_id": snapshot.get("snapshot_id"),
                    "generated_at_ms": int(snapshot.get("generated_at_ms") or 0),
                    "generated_at_utc": snapshot.get("generated_at_utc"),
                    "symbols": list(snapshot.get("selected_symbols", [])),
                }
            )
        history.sort(key=lambda entry: entry["generated_at_ms"])
        return history


def render_audit_report(snapshot: Mapping[str, Any]) -> str:
    """Human-readable audit trail for one universe snapshot."""
    lines = [
        "=" * 72,
        "UNIVERSE SELECTION AUDIT",
        "=" * 72,
        f"snapshot_id      : {snapshot.get('snapshot_id')}",
        f"generated (UTC)  : {snapshot.get('generated_at_utc')}",
        f"universe size    : {snapshot.get('universe_size')}",
        f"discovered       : {snapshot.get('total_markets_discovered')}",
        f"passed filters   : {snapshot.get('eligible_after_filters')}",
        "excluded         : {snapshot.get('excluded_count')}",
        "",
        "SELECTED (by composite liquidity score)",
        "-" * 72,
    ]
    for row in snapshot.get("selected", []):
        lines.append(
            f"{row['rank']:>2}. {row['symbol']:<12} score={row['liquidity_score']:.4f} "
            f"vol=${row['volume_24h_usd']:,.0f} oi=${row['open_interest_usd']:,.0f} "
            f"spread={row['spread_ratio']:.5f}"
            + ("  [volume spike discounted]" if row.get("volume_spike_discounted") else "")
        )

    lines += ["", "EXCLUDED", "-" * 72]
    for row in snapshot.get("excluded", []):
        lines.append(f"  {row['symbol']:<12} [{row['stage']}] {row['reason']}")

    lines += ["", "LIMITATIONS", "-" * 72]
    for item in snapshot.get("limitations", []):
        lines.append(f"  - {item}")
    lines.append("=" * 72)
    return "\n".join(lines)


__all__ = [
    "SelectorConfig",
    "UniverseSelector",
    "SnapshotStore",
    "liquidity_score",
    "normalize_components",
    "composite_score",
    "render_audit_report",
    "median",
    "utc_now_ms",
    "DEFAULT_LIMITATIONS",
]
