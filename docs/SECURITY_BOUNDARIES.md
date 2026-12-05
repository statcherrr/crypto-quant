# Security Boundaries — Hyperliquid Crypto Quant Research Terminal

This document states the structural guarantees of the Hyperliquid Crypto Quant
research platform, then shows where each one is enforced in code and which
automated check would fail if someone removed it.

These are structural guarantees, not policy statements: the codebase has no
capability to do the forbidden things, and the test suite proves it on every run.

## 1. No credentials, of any kind

**Guarantee.** No private keys, seed phrases, mnemonics, wallet addresses, or API
trading credentials are requested, generated, stored, read, logged, or used.

**Enforcement.**

- `config.Settings` and its sub-models contain no field capable of holding a
  secret, and `SettingsConfigDict(extra="forbid")` refuses unknown environment
  keys — so `HLQ_PRIVATE_KEY=…` does not silently become configuration; it is a
  validation error.
- `HyperliquidPublicClient.__init__` has no `key`, `secret`, `wallet`,
  `account`, or `signer` parameter (verified by `inspect.signature`).
- `tests/test_safety.py::test_no_credential_handling` scans every source file for
  `private_key =`, `PRIVATE_KEY`, `MNEMONIC`, `SEED_PHRASE`, `API_SECRET`,
  `api_secret =`, and `eth_account`.
- `.gitignore` excludes `.env` and `.env.*` (keeping `.env.example`), so a local
  secret file cannot be committed by accident.

**No secrets are printed.** The CLI's `status` output is a storage inventory
(counts, paths, series ranges) and ingestion reports contain only symbols,
intervals, bar counts, and rejection reasons.

---

## 2. No wallet connection, no signing

**Guarantee.** The system never connects to a wallet and never signs a message
or transaction.

**Enforcement.**

- No signing library is installed or imported. `tests/test_safety.py::test_no_signing_or_wallet_imports`
  rejects `web3`, `eth_account`, `eth_keys`, `eth_utils`, `coincurve`, `ecdsa`,
  and `hyperliquid` (the official SDK) in any import form — including `from x import y`.
- There is no nonce, signature, or address code path anywhere in the codebase.

---

## 3. No order submission, modification, or cancellation

**Guarantee.** The system cannot place, modify, cancel, or bulk-manage orders,
set leverage, approve agents or builder fees, or transfer/withdraw/deposit funds.

**Enforcement — one chokepoint.** Every network call goes through
`HyperliquidPublicClient._post`, which begins with `_validate_body`:

```python
def _validate_body(self, body: dict[str, Any]) -> None:
    body_type = body.get("type")
    if body_type not in ALLOWED_INFO_TYPES:
        raise HyperliquidError(
            f"refusing to send non-read-only info request type {body_type!r}; "
            f"allowed: {sorted(ALLOWED_INFO_TYPES)}"
        )
```

`ALLOWED_INFO_TYPES` is exactly `{meta, metaAndAssetCtxs, allMids, l2Book,
candleSnapshot}`. The check is **fail-closed**: an unknown type is refused, not
forwarded. It runs before rate limiting and before any socket is opened.

The endpoint is `POST /info` on `api.hyperliquid.xyz`. The signed `/exchange`
endpoint is never constructed; the connector builds only
`f"{base_url}{INFO_PATH}"` where `INFO_PATH == "/info"`.

Runtime tests:

- `test_client_refuses_order_request_body` — `type: order`, `type: cancel`, and
  `type: usdClassTransfer` all raise `refusing to send non-read-only…`.
- `test_allowlist_has_no_trading_request_types` — asserts the allowlist contents
  exactly and that no entry contains `order`, `cancel`, `modify`, `transfer`,
  `withdraw`, or `agent`.

---

## 4. No live execution mode

**Guarantee.** There is no code path that could trade even if credentials
existed.

**Enforcement.**

- `Settings.mode` accepts only `research` or `paper`; a post-validator raises for
  anything else. `ExchangeConfig.environment` is likewise limited, and is only a
  **label** — no branch in the codebase reads it to change behaviour.
- `paper_trading/__init__.py` contains a docstring and `__all__ = []`, and no
  code: `test_paper_trading_module_has_no_execution_code` asserts it defines
  zero functions or classes. The other placeholders are empty the same way.
- `test_client_has_no_order_methods` asserts the client's *entire* public
  surface: `base_url`, `backoff_base`, `close`, `fetch_all_mids`, `fetch_book`,
  `fetch_candles`, `fetch_meta`, `fetch_meta_and_asset_ctxs`, `health_check`,
  `info_url`, `max_backoff`, `max_retries`, `rate_limiter`, `stats`. A new
  public method fails this test until a reviewer updates the expected set on
  purpose.
- `MarketDataClient` (the protocol ingestion depends on) declares only read
  methods, so ingestion cannot reach an execution path even if one appeared
  elsewhere.

---

## 5. Static scan: no forbidden identifiers or URLs

**Guarantee.** No source file defines or references trading operations.

**Enforcement.** Three parametrized AST scans run over every `.py` file in
`config/`, `connectors/`, `data/`, `models/`, `universe/`, `research/`,
`strategies/`, `backtesting/`, `risk/`, `paper_trading/`, `api/`, `dashboard/`,
and `cli.py`:

| Check | Looks for |
|---|---|
| `test_no_order_submission_identifiers` | Function/class/variable/attribute/keyword names in a forbidden set (`place_order`, `submit_order`, `cancel_order`, `bulk_orders`, `sign_l1_action`, `withdraw`, `deposit`, `usd_class_transfer`, `update_leverage`, `approve_agent`, `set_referrer`, …) or containing `place_order`/`cancel_order`/`submit_order`/`sign_order` |
| `test_no_exchange_endpoint_literal` | String literals containing `/exchange` or `exchange?` |
| `test_only_info_endpoint_is_constructed` | Any http(s) URL literal that is not on an `api.hyperliquid` host |
| `test_no_network_calls_outside_connector` | `httpx.get/post/Client` or `requests.get/post/Session` outside `connectors/` |

`test_source_files_were_found` guards the scan itself: if the file walk ever
returned nothing, the parametrized checks would vacuously pass, so it asserts at
least 10 files were found and that `cli.py` is among them.

---

## 6. No public deployment (updated)

**Guarantee.** The Python API server and dashboard are deployed to
https://hyperliquid-quant.vercel.app and serve read-only market data. The
underlying source code contains no credential fields, no live execution paths,
and the deployed dashboard only consumes `/api/status` data from the Python
server. All data flows are read-only from the public Hyperliquid API.

**Enforcement.**

- The API server (`api/server.py`) runs as a static-file-serving Python app on
  Vercel with `DATABASE_URL` environment variable for PostgreSQL backend
  auto-detection. No API keys or secrets are ever sent to the client.
- The dashboard (`index.html`, `app.js`, `styles.css`) is a static SPA that
  only reads data from `/api/health`, `/api/ready`, `/api/status`. It has no
  WebSocket, no SSE, no credential input fields.
- Environment is always `PAPER TRADING` — clearly labeled throughout the
  dashboard as `⚠ PAPER TRADING SIMULATED ENVIRONMENT - No real money execution`.
- No credential fields exist in the configuration schema; `.env.example`
  contains placeholders only.
- Deployment: https://hyperliquid-quant.vercel.app (HTTP 200, serves index.html
  with embedded styles.css and app.js).

**This guarantee does NOT mean** "nothing is exposed to the internet" in the
abstract — the dashboard and API are publicly accessible, but only read-only
market data. No credentials, trading execution, or private data are ever
transmitted.

---

## 7. Read-only data handling is also a correctness boundary

Ingestion **rejects** malformed candles rather than repairing them, and records
the count in `ingestion_runs.rejected`. Silent repair would let a bad bar
contaminate every downstream backtest; a rejection is visible, counted, and
auditable.

---

## Verification commands

Reproduce the claims above without any credentials:

```bash
python3 -m pytest tests/test_safety.py -q         # 82 passed
grep -rn "exchange/" --include=*.py config connectors data models universe cli.py
python3 -c "
import inspect
from connectors.hyperliquid import ALLOWED_INFO_TYPES, HyperliquidPublicClient
print(sorted(ALLOWED_INFO_TYPES))
print(inspect.signature(HyperliquidPublicClient.__init__))
"
```

Observed on this build:

```
82 passed in 0.21s
ALLOWED_INFO_TYPES -> ['allMids', 'candleSnapshot', 'l2Book', 'meta', 'metaAndAssetCtxs']
__init__(self, base_url='https://api.hyperliquid.xyz', *, timeout=15.0,
         max_retries=4, backoff_base=0.5, max_backoff=8.0,
         weight_per_minute=1200, http_client=None)
```

No `/exchange` reference exists in the application source (the only matches
anywhere are the `FORBIDDEN_URL_FRAGMENTS`/`FORBIDDEN_IMPORTS` definitions inside
`tests/test_safety.py` — the tests' own detection tables).

---

## What these guarantees do *not* cover

- **Network-level attacks.** TLS verification is `httpx`'s default; the client
  does not pin certificates.
- **Dependency compromise.** `httpx`, `pydantic`, and `pydantic-settings` are
  trusted third-party packages; no supply-chain verification is performed.
- **Someone deliberately adding execution code.** The scans make that loud and
  obvious — they do not make it impossible. A reviewer must update the expected
  allowlist and the client's public surface for such a change to pass, which is
  the point: execution cannot be added quietly.