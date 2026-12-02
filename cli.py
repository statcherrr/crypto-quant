#!/usr/bin/env python3
"""Command-line entry point for the Hyperliquid quant research system.

Read-only by construction: every command path leads to ``POST /info``.
There is no command that places, modifies, cancels, or transfers anything.

Usage:
    python cli.py universe            # recalculate and print the top-10
    python cli.py ingest --universe   # ingest 1h/4h/1d for selected markets
    python cli.py ingest --symbols BTC,ETH --interval 4h --limit 500
    python cli.py status              # storage + data inventory
    python cli.py quality --symbol BTC --interval 4h
    python cli.py snapshots           # list preserved universe snapshots
    python cli.py backfill --universe --intervals 1h 4h 1d
    python cli.py readiness --universe
    python cli.py pit-as-of <epoch_ms>           # point-in-time reconstruction
    python cli.py funding-feasibility            # funding data feasibility report
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from config import ensure_data_dirs, load_settings
from connectors.hyperliquid import HyperliquidPublicClient
from data import DataStore, quality_report
from data.backup import backup_database, list_backups
from data.ingest import IngestionService
from data.lock import IngestionLock
from data.readiness import evaluate_readiness
from universe import SnapshotStore, UniverseSelector, render_audit_report

logger = logging.getLogger("cli")


def configure_logging(level: str) -> None:
    """Configure stdlib logging for CLI output."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )


def build_services(args: argparse.Namespace):
    """Wire configuration, client, store, and ingestion service together."""
    settings = load_settings()
    ensure_data_dirs(settings)

    if args.universe_size:
        settings = settings.model_copy(
            update={
                "universe": settings.universe.model_copy(
                    update={"size": args.universe_size}
                )
            }
        )

    client = HyperliquidPublicClient(
        base_url=settings.exchange.base_url,
        timeout=settings.exchange.timeout_seconds,
        max_retries=settings.exchange.max_retries,
        backoff_base=settings.exchange.backoff_base_seconds,
        max_backoff=settings.exchange.max_backoff_seconds,
        weight_per_minute=settings.exchange.rate_limit_weight_per_minute,
    )

    selector = UniverseSelector(_selector_config(settings))

    store = DataStore(settings.storage.database_path)
    store.initialize()

    snapshot_store = SnapshotStore(settings.universe.snapshot_dir)
    service = IngestionService(client, store, selector, snapshot_store)
    return settings, client, store, selector, service, snapshot_store


def _selector_config(settings):
    """Translate validated settings into a SelectorConfig."""
    from universe import SelectorConfig

    return SelectorConfig(
        size=settings.universe.size,
        min_volume_24h_usd=settings.universe.min_volume_24h_usd,
        min_open_interest_usd=settings.universe.min_open_interest_usd,
        max_spread_ratio=settings.universe.max_spread_ratio,
        require_order_book=settings.universe.require_order_book,
        volume_spike_lookback_days=settings.universe.volume_spike_lookback_days,
        volume_spike_multiple=settings.universe.volume_spike_multiple,
        weights=dict(settings.universe.weights),
    )


def cmd_universe(args: argparse.Namespace) -> int:
    """Calculate, print, and persist the current universe."""
    settings, client, store, _, service, _ = build_services(args)
    try:
        with IngestionLock(settings.storage.database_path):
            snapshot = service.refresh_universe(
                with_volume_baselines=not args.no_baselines,
                persist=not args.dry_run,
            )
    finally:
        client.close()

    if args.json:
        print(json.dumps(snapshot, indent=2, sort_keys=True))
    else:
        print(render_audit_report(snapshot))

    if snapshot["selected_symbols"]:
        print("\nSelected universe: " + ", ".join(snapshot["selected_symbols"]))
    else:
        print(
            "\nNo markets passed the liquidity filters. This usually means the "
            "exchange returned partial data, or the configured thresholds are "
            "too strict. Check the exclusion reasons above."
        )
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """Ingest candles for explicit symbols or the selected universe."""
    settings, client, store, _, service, _ = build_services(args)
    try:
        with IngestionLock(settings.storage.database_path):
            if args.universe:
                reports = service.ingest_universe_timeframes(
                    args.timeframes or settings.data.eligible_timeframes,
                    limit=args.limit,
                )
            else:
                if not args.symbols:
                    print("error: pass --symbols BTC,ETH or --universe", file=sys.stderr)
                    return 2
                symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
                intervals = args.timeframes or [args.interval]
                reports = []
                for interval in intervals:
                    reports.extend(
                        service.ingest_many(symbols, interval, limit=args.limit)
                    )
    finally:
        client.close()

    if args.json:
        print(json.dumps(reports, indent=2, sort_keys=True))
    else:
        failures = 0
        for report in reports:
            if "error" in report:
                failures += 1
                print(
                    f"FAIL  {report['symbol']:<10} {report['interval']:<4} "
                    f"{report['error']}"
                )
                continue
            print(
                f"OK    {report['symbol']:<10} {report['interval']:<4} "
                f"bars={report['stored']:<5} rejected={report['rejected']:<3} "
                f"gaps={report['missing_bars']:<3} "
                f"last={report['last_bar_utc']}"
            )
        if failures:
            print(f"\n{failures} series failed; see log output above.")
            return 1
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Print storage inventory and recent ingestion runs."""
    settings, client, store, _, _, _ = build_services(args)
    client.close()

    summary = store.summary()
    print(json.dumps(summary, indent=2, sort_keys=True))

    runs = store.recent_runs(limit=10)
    if runs:
        print("\nRecent ingestion runs:")
        for run in runs:
            print(
                f"  #{run['run_id']:<4} {run['symbol']:<10} {run['interval']:<4} "
                f"{run['status']:<6} stored={run['stored']:<5} "
                f"rejected={run['rejected']}"
            )
    return 0


def cmd_quality(args: argparse.Namespace) -> int:
    """Report duplicate/missing/stale diagnostics for stored candles."""
    settings, client, store, _, _, _ = build_services(args)
    client.close()

    candles = store.load_candles(args.symbol, args.interval, limit=args.limit)
    if not candles:
        print(
            f"No stored candles for {args.symbol} {args.interval}. "
            f"Run: python cli.py ingest --symbols {args.symbol} "
            f"--interval {args.interval}",
            file=sys.stderr,
        )
        return 1

    report = quality_report(candles, args.symbol, args.interval)
    report["stored_rows"] = len(candles)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def cmd_snapshots(args: argparse.Namespace) -> int:
    """List preserved universe snapshots (survivorship-bias audit trail)."""
    settings, client, store, _, _, snapshot_store = build_services(args)
    client.close()

    files = snapshot_store.list_snapshots()
    if not files:
        print("No universe snapshots yet. Run: python cli.py universe")
        return 0

    if args.json:
        print(json.dumps(store.universe_history(), indent=2, sort_keys=True))
        return 0

    print(f"{len(files)} snapshot(s) in {snapshot_store.directory}:")
    for item in store.universe_history():
        print(
            f"  {item['generated_at_utc']}  {item['snapshot_id']}  "
            f"{', '.join(item['symbols'])}"
        )
    return 0


def _parse_time(value: str | None) -> int | None:
    """Parse an epoch-ms integer or an ISO-8601 date string into epoch ms."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def _series_covers(
    store,
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
) -> bool:
    """True when stored candles already span [start_ms, end_ms - one step].

    Used by ``--incremental`` to avoid re-downloading a window we already
    hold. Deliberately conservative: a single missing endpoint forces a
    refetch rather than assuming coverage.
    """
    from data import INTERVAL_MS

    step = INTERVAL_MS[interval]
    oldest = store.oldest_timestamp(symbol, interval)
    newest = store.newest_timestamp(symbol, interval)
    if oldest is None or newest is None:
        return False
    return oldest <= start_ms and newest >= end_ms - step


def cmd_backfill(args: argparse.Namespace) -> int:
    """Controlled historical data backfill using the public Hyperliquid API.

    Acquires additional candles for selected symbols and intervals beyond
    what is already stored, respecting the 5000-candle history limit and
    1200 weight/minute rate limit. Designed for research data expansion.

    Idempotent: re-running the same window is safe (INSERT OR REPLACE on
    the (symbol, interval, open_time_ms) primary key).
    """
    settings, client, store, _, service, snapshot_store = build_services(args)
    lock = IngestionLock(settings.storage.database_path)
    lock.acquire()
    try:
        # Determine target symbols and intervals
        if args.universe:
            snap = snapshot_store.load_latest()
            symbols = list(snap.get("selected_symbols", [])) if snap else []
        elif args.symbols:
            symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        else:
            print("error: pass --universe or --symbols", file=sys.stderr)
            return 2

        if not symbols:
            print("error: no symbols specified", file=sys.stderr)
            return 2

        intervals = args.intervals or ["4h"]

        start_ms = _parse_time(args.start)
        end_ms = _parse_time(args.end)

        # Resolve the effective window per interval so incremental coverage
        # checks compare like with like.
        from data import INTERVAL_MS, utc_now_ms

        total_reports = []
        for symbol in symbols:
            for interval in intervals:
                step = INTERVAL_MS[interval]
                win_end = end_ms or utc_now_ms()
                win_start = (
                    start_ms
                    if start_ms is not None
                    else win_end - step * args.limit
                )

                # Incremental mode fetches only the missing part of the target
                # window: the historical gap before the oldest stored bar, or
                # the forward gap after the newest one. It never re-downloads a
                # region already held.
                fetch_start = start_ms
                fetch_end = end_ms
                skip_reason: str | None = None

                if args.incremental and _series_covers(
                    store, symbol, interval, win_start, win_end
                ):
                    skip_reason = "already covered"
                elif args.incremental:
                    stored_oldest = store.oldest_timestamp(symbol, interval)
                    stored_newest = store.newest_timestamp(symbol, interval)
                    if stored_oldest is not None and stored_newest is not None:
                        if stored_newest >= win_end - step:
                            # Fresh at the end: only pre-history may be missing.
                            if stored_oldest <= win_start:
                                skip_reason = "already covered"
                            else:
                                fetch_start = win_start
                                fetch_end = stored_oldest - step
                                if fetch_start > fetch_end:
                                    skip_reason = "already covered"
                        else:
                            # Stale at the end: forward-fill only.
                            fetch_start = max(win_start, stored_newest + step)
                            fetch_end = win_end
                            if fetch_start > fetch_end:
                                skip_reason = "already covered"

                if skip_reason:
                    total_reports.append(
                        {
                            "symbol": symbol,
                            "interval": interval,
                            "status": "skipped",
                            "reason": skip_reason,
                            "requested": 0,
                            "stored": 0,
                            "rejected": 0,
                        }
                    )
                    continue

                try:
                    report = service.ingest_candles(
                        symbol,
                        interval,
                        limit=args.limit,
                        start_time_ms=fetch_start,
                        end_time_ms=fetch_end,
                    )
                except Exception as exc:
                    logging.getLogger("cli").error(
                        "backfill failed for %s %s: %s", symbol, interval, exc
                    )
                    total_reports.append(
                        {
                            "symbol": symbol,
                            "interval": interval,
                            "status": "error",
                            "error": str(exc)[:200],
                        }
                    )
                    continue
                report["symbol"] = symbol
                report["interval"] = interval
                total_reports.append(report)

        if args.json:
            print(json.dumps(total_reports, indent=2, sort_keys=True))
        else:
            successes = 0
            failures = 0
            total_added = 0
            for report in total_reports:
                sym = report.get("symbol", "?")
                intr = report.get("interval", "?")
                stored = report.get("stored", 0)
                rejected = report.get("rejected", 0)
                requested = report.get("requested", 0)
                status = report.get("status")
                ok = status != "error"
                if status == "skipped":
                    print(f"SKIP: {sym:<10} {intr:<4} already covered")
                    continue
                if ok:
                    successes += 1
                    total_added += stored
                else:
                    failures += 1
                print(
                    f"{'OK' if ok else 'FAIL'}: {sym:<10} {intr:<4} "
                    f"requested={requested:<5} stored={stored:<5} "
                    f"rejected={rejected}"
                )
            print(
                f"\nSummary: {successes} series processed, "
                f"{total_added} new candles added, {failures} failures"
            )
    finally:
        try:
            lock.release()
        except Exception:
            pass
        client.close()
    return 0


def cmd_readiness(args: argparse.Namespace) -> int:
    """Research-readiness evaluation per symbol and interval.

    For each symbol/interval, reports candle count, timestamp range, gap
    count, EMA warm-up eligibility, train/validation/test eligibility,
    universe provenance, and overall readiness status.
    """
    settings, client, store, _, _, snapshot_store = build_services(args)
    client.close()

    if args.universe:
        snap = snapshot_store.load_latest()
        symbols = list(snap.get("selected_symbols", [])) if snap else []
        intervals = args.intervals or list(settings.data.eligible_timeframes)
    elif args.symbols:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        intervals = args.intervals or ["4h"]
    else:
        print("error: pass --universe or --symbols", file=sys.stderr)
        return 2

    if not symbols:
        print("error: no symbols specified", file=sys.stderr)
        return 2

    results = []
    for symbol in symbols:
        for interval in intervals:
            results.append(evaluate_readiness(store, symbol, interval))

    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True))
        return 0

    header = (
        f"{'Symbol':<10} {'Interval':<6} {'Candles':<8} "
        f"{'Warm-up':<14} {'Status':<24}"
    )
    print(header)
    print("-" * len(header))
    fully_ready = 0
    for r in results:
        print(
            f"{r['symbol']:<10} {r['interval']:<6} {r['candle_count']:<8} "
            f"{r['ema_warmup']:<14} {r['status']:<24}"
        )
        if r["status"] == "fully_ready":
            fully_ready += 1

    print(f"\nFully ready: {fully_ready}/{len(results)} combinations")
    print("\nLegend:")
    print("  fully_ready            — sufficient clean candles with warm-up")
    print("  insufficient_history   — fewer candles than EMA warm-up minimum")
    print("  insufficient_observations — warm-up met but gaps/duplicates present")
    print("  out_of_sample          — no post-warm-up period for testing")
    return 0


def cmd_pit_universe(args: argparse.Namespace) -> int:
    """Point-in-time universe reconstruction.

    Reconstruct the eligible universe as of an arbitrary timestamp.
    Usage:
      python cli.py pit-as-of <epoch_ms>  # e.g. 1792000000000
    """
    settings, client, store, _, _, snapshot_store = build_services(args)
    client.close()

    obs_ms = _parse_time(args.as_of)
    if obs_ms is None:
        print("error: pass --as-of <epoch_ms or ISO date>", file=sys.stderr)
        return 2

    history = snapshot_store.universe_history()
    result = pit_universe(history, obs_ms)

    if result["status"] == "no_history":
        print(f"No snapshot exists before {args.as_of}")
        return 1

    print(f"Universe as of {result['generated_at_utc']} (snapshot {result['snapshot_id']}):")
    print(", ".join(result["selected_symbols"]))
    return 0


def cmd_funding_feasibility(args: argparse.Namespace) -> int:
    """Report whether historical funding data is obtainable via the public API."""
    from connectors.hyperliquid import ALLOWED_INFO_TYPES

    print("ALLOWED_INFO_TYPES:", sorted(ALLOWED_INFO_TYPES))
    print("fundingHistory in allowlist:", "fundingHistory" in ALLOWED_INFO_TYPES)
    print("Conclusion: historical funding not feasible via unauthenticated public API.")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    """Perform an online SQLite backup with integrity verification."""
    settings, client, store, _, _, _ = build_services(args)
    client.close()

    db_path = settings.storage.database_path
    try:
        backup_path = backup_database(
            db_path,
            backup_dir=args.dir,
        )
        # Verify integrity
        from data.backup import verify_backup
        verify_backup(backup_path)
        print(f"Backup created and verified: {backup_path}")
        # List all backups
        backups = list_backups(args.dir)
        print(f"\n{len(backups)} backup(s) available:")
        for b in backups[:5]:
            print(f"  {b['filename']}  {b['size_bytes']} bytes  {b['created_at']}")
        return 0
    except Exception as exc:
        print(f"error: backup failed: {exc}", file=sys.stderr)
        return 1


def pit_universe(
    universe_history: list[dict[str, Any]],
    obs_ms: int,
) -> dict[str, Any]:
    """Reconstruct the universe as of obs_ms (epoch ms UTC).

    Selects the latest snapshot with generated_at_ms <= obs_ms.
    Returns status + selected_symbols or no_history.
    """
    suitable = [s for s in universe_history if s["generated_at_ms"] <= obs_ms]
    if not suitable:
        return {"status": "no_history", "message": "no snapshot exists before the observation time"}
    latest = suitable[-1]
    return {
        "status": "success",
        "snapshot_id": latest["snapshot_id"],
        "generated_at_utc": latest["generated_at_utc"],
        "selected_symbols": latest["symbols"],
    }


def build_parser() -> argparse.ArgumentParser:
    """Construct the argument parser."""
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description=(
            "Hyperliquid quant research system (read-only public data). "
            "No wallet, no keys, no order submission."
        ),
    )
    parser.add_argument(
        "--log-level", default="INFO", help="Logging level (default INFO)"
    )
    parser.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON"
    )
    parser.add_argument(
        "--universe-size", type=int, default=None, help="Override universe size"
    )

    sub = parser.add_subparsers(dest="command", required=True)

    universe = sub.add_parser("universe", help="Recalculate the universe")
    universe.add_argument(
        "--no-baselines",
        action="store_true",
        help="Skip daily-candle volume baselines (faster, no spike discount)",
    )
    universe.add_argument(
        "--dry-run", action="store_true", help="Do not persist the snapshot"
    )
    universe.set_defaults(func=cmd_universe)

    ingest = sub.add_parser("ingest", help="Ingest historical candles")
    ingest.add_argument("--symbols", help="Comma-separated symbols, e.g. BTC,ETH")
    ingest.add_argument(
        "--interval", default="4h", help="Timeframe for --symbols (default 4h)"
    )
    ingest.add_argument(
        "--timeframes",
        nargs="+",
        default=None,
        help="Multiple timeframes, e.g. --timeframes 1h 4h 1d",
    )
    ingest.add_argument(
        "--universe",
        action="store_true",
        help="Ingest the currently selected universe instead of --symbols",
    )
    ingest.add_argument(
        "--limit", type=int, default=500, help="Candles per symbol (default 500)"
    )
    ingest.set_defaults(func=cmd_ingest)

    status = sub.add_parser("status", help="Storage inventory")
    status.set_defaults(func=cmd_status)

    quality = sub.add_parser("quality", help="Data quality report")
    quality.add_argument("--symbol", required=True)
    quality.add_argument("--interval", default="4h")
    quality.add_argument("--limit", type=int, default=1000)
    quality.set_defaults(func=cmd_quality)

    snapshots = sub.add_parser("snapshots", help="List universe snapshots")
    snapshots.set_defaults(func=cmd_snapshots)

    backfill = sub.add_parser(
        "backfill", help="Controlled historical data backfill"
    )
    backfill.add_argument(
        "--universe",
        action="store_true",
        help="Backfill the currently selected universe",
    )
    backfill.add_argument("--symbols", help="Comma-separated symbols, e.g. BTC,ETH")
    backfill.add_argument(
        "--intervals",
        nargs="+",
        default=None,
        help="Multiple timeframes, e.g. --intervals 1h 4h 1d",
    )
    backfill.add_argument(
        "--limit",
        type=int,
        default=500,
        help="Candles per symbol per interval (default 500)",
    )
    backfill.add_argument(
        "--start",
        default=None,
        help="Window start: epoch ms or ISO date (default: limit bars before now)",
    )
    backfill.add_argument(
        "--end",
        default=None,
        help="Window end: epoch ms or ISO date (default: now)",
    )
    backfill.add_argument(
        "--incremental",
        action="store_true",
        help="Skip series already covering the requested window",
    )
    backfill.set_defaults(func=cmd_backfill)

    readiness = sub.add_parser(
        "readiness", help="Research-readiness evaluation"
    )
    readiness.add_argument(
        "--universe",
        action="store_true",
        help="Evaluate the currently selected universe",
    )
    readiness.add_argument("--symbols", help="Comma-separated symbols, e.g. BTC,ETH")
    readiness.add_argument(
        "--intervals",
        nargs="+",
        default=None,
        help="Multiple timeframes, e.g. --intervals 1h 4h 1d",
    )
    readiness.set_defaults(func=cmd_readiness)

    pit = sub.add_parser("pit-as-of", help="Point-in-time universe reconstruction")
    pit.add_argument(
        "--as-of",
        help="Epoch milliseconds or ISO-8601 date to reconstruct as of",
    )
    pit.set_defaults(func=cmd_pit_universe)

    funding = sub.add_parser(
        "funding-feasibility", help="Report funding data feasibility"
    )
    funding.set_defaults(func=cmd_funding_feasibility)

    backup = sub.add_parser("backup", help="Backup the SQLite database")
    backup.add_argument(
        "--dir", default=None, help="Backup directory (default: HLQ_BACKUP_DIR or /var/data/backups)"
    )
    backup.set_defaults(func=cmd_backup)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.log_level)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:  # surface a clean error, keep the traceback in logs
        logging.getLogger("cli").exception("command failed: %s", exc)
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
