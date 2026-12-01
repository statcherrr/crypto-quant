# Research Datasets — Phase 2

## Overview

This document specifies the research dataset builder that combines normalized OHLCV,
market metadata, funding observations (when available), historical universe snapshots,
and derived features into reproducible datasets for Phase 2 research.

A generated dataset must be **reproducible** from the same underlying inputs and
configuration. Datasets are built using the `features/` module and the Phase 1
SQLite store.

## Dataset Builder API

The dataset builder is not a single function but a pattern of operations using the
Phase 1 and Phase 2 components. Below is the specification.

### 1. Initialization

```python
from data import DataStore
from universe import SnapshotStore, UniverseSelector, SelectorConfig
from features.engine import FeatureEngine
from features.models import FeatureVersion

# Phase 1 data store
store = DataStore("data/market_data.db")

# Phase 1 universe snapshot store (populated by cli.py universe)
snapshot_store = SnapshotStore("var/universe_snapshots")

# Initial feature engine with point-in-time guarantees
engine = FeatureEngine(
    store,
    snapshot_store=snapshot_store,
    default_universe=None,  # will be filled per-dataset
)
```

### 2. Dataset Configuration

A dataset configuration describes what to build:

```python
@dataclass
class DatasetConfig:
    symbol: str              # Target symbol (e.g. "BTC")
    start_ts_ms: int       # Inclusive start timestamp (epoch ms UTC)
    end_ts_ms: int         # Exclusive end timestamp (epoch ms UTC)
    timeframe: SupportedInterval  # e.g. "1h", "4h", "1d"
    features: list[str]    # Feature names to include (e.g. ["ret_1h", "sma_20"])
    universe_size: int = 10  # number of top markets (if cross-sectional)
    version: str = "1.0"   # dataset engine version
```

### 3. Dataset Generation

```python
def generate_dataset(config: DatasetConfig) -> dict[str, Any]:
    """Generate a research dataset with provenance."""
    
    # 1. Verify the date range is valid
    assert config.start_ts_ms < config.end_ts_ms, "start must be before end"
    
    # 2. Find universe snapshots that overlap with this date range
    #    We need at least one snapshot whose generated_at_ms falls within [start, end)
    #    or that covers the period.
    history = snapshot_store.universe_history()
    relevant_snapshots = [
        s for s in history
        if s["generated_at_utc"] is not None
        and _within_range(s["generated_at_ms"], config.start_ts_ms, config.end_ts_ms)
    ]
    
    # 3. For each observation timestamp, compute features
    rows = []
    current_ts = config.start_ts_ms
    
    # Use a sensible step size (e.g., 1 hour for 1H features, 1 day for 1D features)
    step = _step_for_timeframe(config.timeframe)
    
    while current_ts < config.end_ts_ms:
        # Get the universe current at this timestamp
        universe = engine.current_universe(current_ts)
        universe_size = len(universe) if universe else 0
        
        # Query candles point-in-time for the symbol/interval
        candles = engine.query_candles(
            config.symbol,
            config.timeframe,
            current_ts,
            lookback_bars=200,  # generous lookback
        )
        
        # Compute each requested feature
        row = {
            "symbol": config.symbol,
            "timestamp_ms": current_ts,
            "timeframe": config.timeframe,
            "universe_size": universe_size,
        }
        
        # Compute features and collect values
        for feat_name in config.features:
            feat_result = engine.compute_feature(
                feat_name,
                FeatureContext(
                    symbol=config.symbol,
                    interval=config.timeframe,
                    observation_timestamp_ms=current_ts,
                    candle_timestamp_ms=current_ts,  # or the specific candle's open time
                    lookback_start_ms=None,  # or compute based on feature
                    universe_symbols=universe,
                ),
            )
            row[feat_name] = feat_result.value
            row[f"{feat_name}_missing_reason"] = feat_result.missing_reason
            row[f"{feat_name}_version"] = str(feat_result.feature_version)
        
        # Add provenance
        row["dataset_version"] = config.version
        row["generated_at_ms"] = utc_now_ms()
        
        rows.append(row)
        
        current_ts += step
    
    # 4. Return dataset with metadata
    return {
        "symbol": config.symbol,
        "timeframe": config.timeframe,
        "start_ts_ms": config.start_ts_ms,
        "end_ts_ms": config.end_ts_ms,
        "rows": rows,
        "row_count": len(rows),
        "features": config.features,
        "universe_snapshots_used": len(relevant_snapshots),
        "provenance": {
            "engine_version": str(engine),
            "feature_versions": {
                feat: str(engine.compute_feature(feat, ...).feature_version)
                for feat in config.features
            },
        },
    }
```

### 4. Provenance and Reproducibility

Every generated dataset includes:

```json
{
  "provenance": {
    "engine_version": "features.engine.FeatureEngine",
    "feature_versions": {
      "ret_1h": "returns.1.0.0",
      "sma_20": "trend.1.0.0",
      "atr": "volatility.1.0.0",
      ...
    },
    "feature_engine_version": "features 1.0.0",
    "data_store_path": "data/market_data.db",
    "snapshot_store_path": "var/universe_snapshots",
    "snapshot_ids": ["abc123def456...", ...],  # IDs of snapshots that overlap the period
    "generated_at_ms": 1731244800000,
    "dataset_config": {
      "symbol": "BTC",
      "timeframe": "1h",
      "start_ts_ms": 1700000000000,
      "end_ts_ms": 1730000000000,
      "features": ["ret_1h", "sma_20", "rv_14"],
      "universe_size": 10,
    }
  }
}
```

**Reproducibility**: Given the same configuration, same Phase 1 data store (same
SQLite file with same candles), and same snapshot store (same universe snapshots),
the dataset can be regenerated identically. The feature versions are embedded in
the provenance so downstream consumers can pin exact computation logic.

**Note on data changes**: If the underlying SQLite store is modified (new candles
ingested, snapshot rewritten), regenerating the dataset may produce different
results for periods affected by the data change. This is expected — the point-in-time
guarantees mean features at T use data available at T, and if the data at T changes,
the feature value changes accordingly.

### 5. Example: Generating a 1H Return Dataset

```python
config = DatasetConfig(
    symbol="BTC",
    start_ts_ms=1700000000000,   # ~Nov 27 2023
    end_ts_ms=1730000000000,     # ~Nov 29 2026 (now)
    timeframe="1h",
    features=["ret_1h", "log_ret_1h", "mom_5h"],
    version="1.0",
)

dataset = generate_dataset(config)
print(f"Generated {dataset['row_count']} rows for {dataset['symbol']}/{dataset['timeframe']}")
print(f"Features: {dataset['features']}")
print(f"Date range: {dataset['start_ts_ms']} to {dataset['end_ts_ms']}")
print(f"Provenance: {dataset['provenance']['feature_versions']}")
```

### 6. Synthetic Leakage Tests

The dataset builder should be testable with synthetic data that proves no
look-ahead bias:

```python
def test_dataset_no_look_ahead():
    """Generate a dataset with a synthetic price path that rises in the future,
    and verify that features at earlier timestamps do not reflect the future rise."""
    
    # Set up a synthetic price: $100 at T-1h, $100 at T, $150 at T+1h
    # The feature at T should use only the $100 data, not the $150 future data
    
    config = DatasetConfig(
        symbol="SYNTH",
        start_ts_ms=synthetic_T_minus_1h,
        end_ts_ms=synthetic_T_plus_1h,
        timeframe="1h",
        features=["ret_1h"],
    )
    
    dataset = generate_dataset(config)
    
    # Find the row at T (the last row before the future price)
    row_at_T = [r for r in dataset["rows"] if r["timestamp_ms"] == synthetic_T]
    assert len(row_at_T) == 1
    
    # The 1H return at T should be 0% (price didn't change in the 1H bar ending at T)
    # NOT 50% (which would happen if the future $150 price were included)
    ret = row_at_T[0]["ret_1h"]
    assert ret == 0.0, f"Expected 0.0, got {ret}"
```

## Dataset Formats

### JSON Lines (.jsonl)

Each row is a JSON object, one per line. This format is ideal for streaming
processing and large datasets.

```jsonl
{"symbol":"BTC","timestamp_ms":1730000000000,"timeframe":"1h","ret_1h":0.021,"log_ret_1h":0.0208,"mom_5h":null,"universe_size":10,"dataset_version":"1.0"}
```

### Parquet (optional)

For large datasets, Parquet provides columnar compression and type preservation.
The schema would include all feature columns plus metadata columns.

## Known Limitations

- **Funding data**: Phase 1 does not persist funding rates. Dataset rows will have
  None for all funding-related features (funding_rate, funding_average_24h, etc.)
  unless a future Phase 2 extension stores funding during ingestion.
- **Universe snapshot gaps**: If no universe snapshot exists for a given period,
  cross-sectional features (mom_rank, vol_rank, etc.) will return None for all rows
  in that period.
- **Incomplete candle handling**: The most recent bar in any period may be incomplete,
  leading to None values for features that depend on a complete bar.
- **Feature version drift**: If the feature engine is updated (new versions of
  `ret_1h`, `sma_20`, etc.), previously generated datasets may use different
  computation logic. The dataset versioning in provenance mitigates this, but
  upgrading the engine requires re-generating datasets.

## Integration with Existing Phase 1

The dataset builder uses only Phase 1 infrastructure:

- **Candles**: from `data.DataStore` (SQLite), same schema as `cli.py status`
- **Universe snapshots**: from `SnapshotStore` and `universe_snapshots` table,
  populated by `cli.py universe`
- **No new dependencies**: only `features/`, `data/`, `universe/`, and stdlib
- **No network**: all data is local; no API calls during dataset generation
- **No credentials**: read-only, no API keys needed

## recommended Workflow

```bash
# 1. Ensure Phase 1 data is up to date
python3 cli.py ingest --symbols BTC ETH --timeframes 1h 4h 1d --limit 100

# 2. Ensure universe snapshots exist
python3 cli.py universe --no-baselines --dry-run

# 3. Generate a dataset
python3 -c "
from features.engine import FeatureEngine
from data import DataStore
from universe import SnapshotStore
from docs.RESEARCH_DATASETS import DatasetConfig, generate_dataset
import json

store = DataStore('data/market_data.db')
snapshot_store = SnapshotStore('var/universe_snapshots')
engine = FeatureEngine(store, snapshot_store=snapshot_store)

config = DatasetConfig(
    symbol='BTC',
    start_ts_ms=1730000000000,  # recent start
    end_ts_ms=1733000000000,    # recent end
    timeframe='1h',
    features=['ret_1h', 'sma_20', 'rv_14'],
    version='1.0',
)

dataset = generate_dataset(config)
with open('btc_1h_dataset.jsonl', 'w') as f:
    for row in dataset['rows']:
        f.write(json.dumps(row) + '\n')

print(f'Dataset: {dataset[\"row_count\"]} rows, {dataset[\"provenance\"]}')
"

# 4. Verify the dataset
python3 -c "
import json
with open('btc_1h_dataset.jsonl') as f:
    rows = [json.loads(line) for line in f]
print(f'Rows: {len(rows)}')
print(f'Sample row keys: {list(rows[0].keys())}')
print(f'All ret_1h values not None: {all(r[\"ret_1h\"] is not None for r in rows)}')
"
```
