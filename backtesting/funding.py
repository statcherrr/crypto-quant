"""Funding payment accounting for the backtesting engine.

``FundingAccount`` tracks simulated funding payments between long and short
traders in a perpetual futures backtest.  The critical design decision, based
on the Phase 2.1 audit, is that funding features return ``None`` with explicit
provenance until a future extension persists historical funding rates from
``metaAndAssetCtxs``.

This module models the *accounting* side of funding: given a notional and a
funding rate, it computes the payment amount and records it.  It does not
attempt to ingest or compute funding rates from exchange data — that is a
future milestone.  When no rate is available, the account records ``None``
with a provenance note documenting the Phase 1 limitation.

Security boundaries
-------------------
- No exchange interaction.
- No credential involvement.
- Funding accounting is purely internal and deterministic.
- When funding rates are unavailable, the contract is explicit: None with
  provenance, never fabricated zero.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class FundingAccount:
    """Accounting for simulated funding payments in a perpetual futures backtest.

    Funding in perpetual futures is the periodic payment between long and short
    traders to keep the mark price close to the index price.  In a real system,
    funding rates are published by the exchange at regular intervals (e.g. every
    8 hours).  In Phase 1, funding rates are not persisted from
    ``metaAndAssetCtxs``, so all funding features return ``None`` with explicit
    provenance (established in Phase 2.1).

    This class models the *accounting* only: given a funding rate and notional,
    it computes the payment amount.  It does not compute or ingest rates.

    Parameters
    ----------
    funding_rate : float | None, optional
        The periodic funding rate (as a fraction, e.g. 0.0001 = 0.01%).  If
        ``None``, no funding payments are recorded (the default, reflecting
        the Phase 1 limitation).
    funding_interval_ms : int, optional
        The interval between funding payments in epoch ms.  Defaults to
        ``8_640_000`` (8 hours).
    """
    DEFAULT_FUNDING_INTERVAL_MS = 8_640_000  # 8 hours

    def __init__(
        self,
        *,
        funding_rate: float | None = None,
        funding_interval_ms: int = DEFAULT_FUNDING_INTERVAL_MS,
    ) -> None:
        self.funding_rate = funding_rate  # None means unavailable
        self.funding_interval_ms = funding_interval_ms
        self._total_paid: float = 0.0  # paid by longs (positive)
        self._total_received: float = 0.0  # received by shorts (positive)
        # Per-notional tracking for auditability
        self._payment_history: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Payment recording
    # ------------------------------------------------------------------

    def record_payment(self, event: Any) -> None:
        """Record a funding payment event.

        The event should be a dict-like or object with the following fields:
        - ``symbol``: the contract symbol
        - ``timestamp_ms``: epoch ms when the payment applies
        - ``rate``: the funding rate (fraction), or None if unavailable
        - ``long_notional``: notional of the long position
        - ``short_notional``: notional of the short position

        If ``rate`` is None, the payment is recorded with provenance noting
        the Phase 1 limitation, and no monetary amount is moved.
        """
        # Extract fields from the event
        symbol = getattr(event, "symbol", getattr(event, "symbol", "UNKNOWN"))
        ts = getattr(event, "timestamp_ms", 0)
        rate = getattr(event, "rate", None)
        long_notional = getattr(event, "long_notional", 0.0)
        short_notional = getattr(event, "short_notional", 0.0)

        # Determine if a monetary payment occurs
        if rate is None:
            # Funding rate unavailable: record provenance, no monetary movement
            self._payment_history.append({
                "symbol": symbol,
                "timestamp_ms": ts,
                "rate": None,
                "long_notional": long_notional,
                "short_notional": short_notional,
                "payment_paid": 0.0,
                "payment_received": 0.0,
                "reason": "funding_rate_unavailable_phase_1_limit",
            })
            # Record provenance note in the event
            logger.debug(
                "Funding payment at %s for %s: rate None — Phase 1 does not "
                "persist historical funding rates; no payment recorded",
                ts, symbol,
            )
            return

        # Rate is available: compute payments
        # Funding = rate * notional (for the interval)
        # The standard formula: funding = rate * notional
        # Longs pay if rate > 0, receive if rate < 0 (negative rate = funding to shorts)
        # Shorts pay if rate < 0, receive if rate > 0

        payment_long = long_notional * rate
        payment_short = short_notional * rate

        # Sign convention: positive payment means money moving *to* that party
        # Longs pay when rate > 0 (positive funding), receive when rate < 0
        # Shorts pay when rate < 0 (negative funding), receive when rate > 0

        self._total_paid += max(payment_long, 0.0)  # longs pay positive portion
        self._total_received += max(payment_short, 0.0)  # shorts receive positive portion

        # Net: if payment_long > 0, longs paid; if payment_short > 0, shorts received
        # The total system balance should conserve: total_paid ≈ total_received
        # (minus any small discretization differences)

        self._payment_history.append({
            "symbol": symbol,
            "timestamp_ms": ts,
            "rate": rate,
            "long_notional": long_notional,
            "short_notional": short_notional,
            "payment_paid": payment_long,
            "payment_received": payment_short,
            "reason": "funding_rate_applied",
        })

        logger.debug(
            "Funding payment at %s for %s: rate=%.6f long_notional=%.2f "
            "short_notional=%.2f paid=%.2f received=%.2f",
            ts, symbol, rate, long_notional, short_notional,
            payment_long, payment_short,
        )

    # ------------------------------------------------------------------
    # Summary accessors
    # ------------------------------------------------------------------

    @property
    def total_paid(self) -> float:
        """Total funding paid by longs (positive = outflow from portfolio)."""
        return self._total_paid

    @property
    def total_received(self) -> float:
        """Total funding received by shorts (positive = inflow to portfolio)."""
        return self._total_received

    @property
    def total_net(self) -> float:
        """Net funding flow: paid - received.  Zero implies perfect conservation."""
        return self._total_paid - self._total_received

    def payment_history(self) -> list[dict[str, Any]]:
        """Return a copy of the payment history for auditability."""
        return self._payment_history.copy()

    def reset(self) -> None:
        """Reset all accumulated totals and history."""
        self._total_paid = 0.0
        self._total_received = 0.0
        self._payment_history = []

    def copy(self) -> FundingAccount:
        """Return a shallow copy with the same configuration."""
        return FundingAccount(
            funding_rate=self.funding_rate,
            funding_interval_ms=self.funding_interval_ms,
        )
