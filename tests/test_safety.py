"""Phase 1 safety tests.

Two layers:

1. **Static** — parse every Phase 1 source file with ``ast`` and assert there
   is no route to the signed ``/exchange`` endpoint, no signing library, no
   order-submission identifier, and no credential handling.

2. **Runtime** — assert the connector's request allowlist refuses anything
   that is not a documented read-only info request, and that the client
   exposes no order-like method.

These tests fail loudly if someone later bolts an execution path onto the
research codebase.
"""

from __future__ import annotations

import ast
import inspect
import os
import re

import pytest

from connectors.hyperliquid import ALLOWED_INFO_TYPES, HyperliquidPublicClient

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Directories that make up the Phase 1 application surface.
SOURCE_PACKAGES = [
    "config",
    "connectors",
    "data",
    "models",
    "universe",
    "research",
    "strategies",
    "backtesting",
    "risk",
    "portfolio",
    "paper_trading",
    "api",
    "dashboard",
]
ROOT_MODULES = ["cli.py"]

#: Anything matching these would be an order-submission or account-control path.
FORBIDDEN_IDENTIFIERS = {
    "place_order",
    "place_orders",
    "submit_order",
    "send_order",
    "create_order",
    "cancel_order",
    "cancel_orders",
    "modify_order",
    "bulk_orders",
    "bulk_modify",
    "bulk_cancel",
    "sign_order",
    "sign_l1_action",
    "exchange_endpoint",
    "withdraw",
    "deposit",
    "usd_class_transfer",
    "spot_transfer",
    "approve_builder_fee",
    "approve_agent",
    "update_leverage",
    "set_referrer",
}

#: Third-party modules that would imply key handling or signing.
FORBIDDEN_IMPORTS = {
    "web3",
    "eth_account",
    "eth_keys",
    "eth_utils",
    "coincurve",
    "ecdsa",
    "hyperliquid",
    "hyperliquid.exchange",
    "hyperliquid.utils",
}

#: Endpoint fragments that must never appear in a string literal.
FORBIDDEN_URL_FRAGMENTS = ["/exchange", "exchange?"]


def _iter_source_files():
    """Yield every Phase 1 Python source file."""
    for package in SOURCE_PACKAGES:
        package_dir = os.path.join(PROJECT_ROOT, package)
        for root, _dirs, files in os.walk(package_dir):
            if "__pycache__" in root:
                continue
            for name in files:
                if name.endswith(".py"):
                    yield os.path.join(root, name)
    for module in ROOT_MODULES:
        path = os.path.join(PROJECT_ROOT, module)
        if os.path.exists(path):
            yield path


SOURCE_FILES = sorted(_iter_source_files())


def test_source_files_were_found():
    """Guard against a silently empty static scan."""
    assert len(SOURCE_FILES) >= 10
    names = {os.path.basename(path) for path in SOURCE_FILES}
    assert "cli.py" in names


# ---------------------------------------------------------------- static checks


@pytest.mark.parametrize(
    "path", SOURCE_FILES, ids=[os.path.relpath(p, PROJECT_ROOT) for p in SOURCE_FILES]
)
def test_no_exchange_endpoint_literal(path):
    """No source file may contain a literal reference to the signed endpoint."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.lower()
            for fragment in FORBIDDEN_URL_FRAGMENTS:
                assert fragment not in lowered, (
                    f"{path} references the signed endpoint fragment "
                    f"{fragment!r} at line {node.lineno}"
                )


@pytest.mark.parametrize(
    "path", SOURCE_FILES, ids=[os.path.relpath(p, PROJECT_ROOT) for p in SOURCE_FILES]
)
def test_no_order_submission_identifiers(path):
    """No function, class, or attribute may be named like an order action."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)

    for node in ast.walk(tree):
        name = None
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
        elif isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.keyword) and node.arg:
            name = node.arg

        if name is None:
            continue
        lowered = name.lower()
        if lowered in FORBIDDEN_IDENTIFIERS:
            raise AssertionError(
                f"{path} uses forbidden trading identifier {name!r} "
                f"at line {getattr(node, 'lineno', '?')}"
            )
        for pattern in ("place_order", "cancel_order", "submit_order", "sign_order"):
            assert pattern not in lowered, (
                f"{path} defines order-like name {name!r}"
            )


@pytest.mark.parametrize(
    "path", SOURCE_FILES, ids=[os.path.relpath(p, PROJECT_ROOT) for p in SOURCE_FILES]
)
def test_no_signing_or_wallet_imports(path):
    """No signing, wallet, or exchange-SDK imports anywhere in Phase 1."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert alias.name not in FORBIDDEN_IMPORTS, (
                    f"{path} imports {alias.name}"
                )
                assert root not in FORBIDDEN_IMPORTS, f"{path} imports {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            root = module.split(".")[0]
            assert module not in FORBIDDEN_IMPORTS, f"{path} imports from {module}"
            assert root not in FORBIDDEN_IMPORTS, f"{path} imports from {module}"


@pytest.mark.parametrize(
    "path", SOURCE_FILES, ids=[os.path.relpath(p, PROJECT_ROOT) for p in SOURCE_FILES]
)
def test_no_credential_handling(path):
    """No source file may read or reference private key material."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()

    forbidden_patterns = [
        r"private[_ ]?key\s*=",
        r"PRIVATE_KEY",
        r"MNEMONIC",
        r"SEED_PHRASE",
        r"API_SECRET",
        r"api_secret\s*=",
        r"eth_account",
    ]
    for pattern in forbidden_patterns:
        match = re.search(pattern, text)
        assert match is None, (
            f"{path} appears to handle credentials (matched {pattern!r})"
        )


@pytest.mark.parametrize(
    "path", SOURCE_FILES, ids=[os.path.relpath(p, PROJECT_ROOT) for p in SOURCE_FILES]
)
def test_only_info_endpoint_is_constructed(path):
    """Every URL literal must point at a public host, never a signed path."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if re.match(r"^https?://[A-Za-z0-9.-]", value):
                assert "api.hyperliquid" in value, (
                    f"{path} hardcodes unrelated URL {value!r}"
                )
                assert "/exchange" not in value


# ---------------------------------------------------------------- runtime checks


def test_allowlist_has_no_trading_request_types():
    lowered = {item.lower() for item in ALLOWED_INFO_TYPES}
    assert lowered == {
        "meta",
        "metaandassetctxs",
        "allmids",
        "l2book",
        "candlesnapshot",
    }
    for forbidden in ("order", "cancel", "modify", "transfer", "withdraw", "agent"):
        for item in lowered:
            assert forbidden not in item


def test_client_has_no_order_methods():
    """The public client's surface is market data only."""
    client = HyperliquidPublicClient()
    try:
        public_api = {
            name for name in dir(client) if not name.startswith("_")
        }
    finally:
        client.close()

    assert public_api == {
        "base_url",
        "backoff_base",
        "close",
        "fetch_all_mids",
        "fetch_book",
        "fetch_candles",
        "fetch_meta",
        "fetch_meta_and_asset_ctxs",
        "health_check",
        "info_url",
        "max_backoff",
        "max_retries",
        "rate_limiter",
        "stats",
    }


def test_client_refuses_order_request_body():
    client = HyperliquidPublicClient()
    try:
        with pytest.raises(Exception, match="non-read-only"):
            client._post({"type": "order", "orders": [{"oid": 1}]})
        with pytest.raises(Exception, match="non-read-only"):
            client._post({"type": "cancel", "cancels": []})
        with pytest.raises(Exception, match="non-read-only"):
            client._post({"type": "usdClassTransfer", "amount": "1"})
    finally:
        client.close()


def test_client_constructor_accepts_no_credentials():
    """There is no parameter through which a key could be supplied."""
    signature = inspect.signature(HyperliquidPublicClient.__init__)
    params = set(signature.parameters)
    assert params == {
        "self",
        "base_url",
        "timeout",
        "max_retries",
        "backoff_base",
        "max_backoff",
        "weight_per_minute",
        "http_client",
    }
    for name in params:
        for fragment in ("key", "secret", "wallet", "account", "signer"):
            assert fragment not in name.lower()


def test_paper_trading_module_has_no_execution_code():
    """Phase 1's paper trading package must remain a placeholder."""
    path = os.path.join(PROJECT_ROOT, "paper_trading", "__init__.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    definitions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    assert definitions == []
    assert tree.body and isinstance(tree.body[0], ast.Expr)  # docstring only


def test_no_network_calls_outside_connector():
    """Only the connector and its tests may make HTTP calls."""
    offenders = []
    for path in SOURCE_FILES:
        relative = os.path.relpath(path, PROJECT_ROOT)
        if relative.startswith(os.path.join("connectors", "")):
            continue
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        if re.search(r"httpx\.(get|post|Client)|requests\.(get|post|Session)", text):
            offenders.append(relative)
    assert offenders == [], f"unexpected network code in {offenders}"
