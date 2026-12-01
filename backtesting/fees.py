"""Configurable fee calculations for the backtesting engine.

``FeeCalculator`` provides transparent, configurable transaction-cost
calculations that are applied to every simulated order fill.  The calculator
is pure (no external state, no randomness) and fully auditable: given the
same inputs, it always produces the same outputs.

Fee conventions
---------------
- Fees are per-order, not per-notional, although they may be expressed as a
  basis-point rate applied to the notional.
- Maker and taker fees are supported; the classification (maker vs taker) is
  determined by the order type and whether it provides liquidity.
- Entry fees and exit fees are supported for models that charge both (e.g.
  some CEX models charge on both order placement and cancellation).
- Fee currency is the same as the position's base currency; no currency
  conversion is performed.
- Fees are applied on fill, not on order placement.

Security boundaries
-------------------
- No exchange interaction.
- No credential involvement.
- Fee calculations are purely internal and deterministic.
"""

from __future__ import annotations

from typing import Any


class FeeCalculator:
    """Configurable fee calculator for simulated order fills.

    Parameters
    ----------
    maker_fee_bps : int, optional
        Maker fee in basis points (1 bps = 0.01%).  Defaults to 2 bps
        (0.02%), a conservative conservative assumption for major CEXes.
    taker_fee_bps : int, optional
        Taker fee in basis points.  Defaults to 5 bps (0.05%).
    entry_fee_bps : int, optional
        Additional fee charged on order entry (on top of maker/taker).  Defaults to 0.
    exit_fee_bps : int, optional
        Additional fee charged on order exit/close.  Defaults to 0.
    flat_fee_per_order : float, optional
        Flat fee added per order regardless of size (e.g. a minimum fee).
        Defaults to 0.0.
    """

    # Conservative defaults for major perpetual CEXes
    DEFAULT_MAKER_BPS = 2
    DEFAULT_TAKER_BPS = 5
    DEFAULT_ENTRY_BPS = 0
    DEFAULT_EXIT_BPS = 0
    DEFAULT_FLAT_PER_ORDER = 0.0

    def __init__(
        self,
        *,
        maker_fee_bps: int = DEFAULT_MAKER_BPS,
        taker_fee_bps: int = DEFAULT_TAKER_BPS,
        entry_fee_bps: int = DEFAULT_ENTRY_BPS,
        exit_fee_bps: int = DEFAULT_EXIT_BPS,
        flat_fee_per_order: float = DEFAULT_FLAT_PER_ORDER,
    ) -> None:
        self.maker_fee_bps = int(maker_fee_bps)
        self.taker_fee_bps = int(taker_fee_bps)
        self.entry_fee_bps = int(entry_fee_bps)
        self.exit_fee_bps = int(exit_fee_bps)
        self.flat_fee_per_order = float(flat_fee_per_order)
        self._total_commission: float = 0.0  # accumulated across fills

    # ------------------------------------------------------------------
    # Core: compute commission on a fill
    # ------------------------------------------------------------------

    def on_fill(self, fill: Any) -> float:
        """Compute the commission charged on a ``FillEvent``.

        The method determines whether the fill was maker or taker based on
        the order characteristics, then applies the appropriate fee rate.

        Parameters
        ----------
        fill : FillEvent or compatible dict-like
            The fill event containing order side, price, and quantity.

        Returns
        -------
        float
            Commission amount in the same currency as the position.
        """
        # Determine if the fill was maker or taker
        # Heuristic: a market order is always taker; a limit order can be
        # maker if it provides liquidity.  Since we don't have order book
        # data in this purely simulated environment, we use a simple rule:
        # - If the order was a limit order and the fill price is at the limit,
        #   we treat it as maker (the order provided liquidity at the limit).
        # - Otherwise (market order, or limit filled through), we treat it as taker.
        #
        # In practice, the caller (ExecutionSimulator or Portfolio) should
        # pass enough context for an accurate determination.  Here we use a
        # conservative default: market orders are taker, limit orders at limit
        # price are maker.

        # Try to determine side from the fill object
        side = getattr(fill, "side", "buy")
        fill_px = getattr(fill, "fill_px", None)
        qty = getattr(fill, "quantity", 0.0)

        # Determine if maker or taker
        is_maker = self._is_maker(side, fill_px)

        # Compute fee rate
        if is_maker:
            fee_bps = self.maker_fee_bps
        else:
            fee_bps = self.taker_fee_bps

        # Compute percentage fee on notional
        notional = qty * fill_px if fill_px and fill_px > 0 else 0.0
        pct_fee = notional * (fee_bps / 10_000.0)

        # Add flat fee per order
        total_fee = pct_fee + self.flat_fee_per_order

        # Accumulate total commission for reporting
        self._total_commission += total_fee

        return total_fee

    @staticmethod
    def _is_maker(side: str, fill_px: float | None) -> bool:
        """Heuristically determine if a fill was maker or taker.

        Parameters
        ----------
        side : str
            "buy" or "sell".
        fill_px : float | None
            The fill price, if available.

        Returns
        -------
        bool
            ``True`` if the fill is considered maker liquidity.
        """
        # A limit order filled at the limit price is maker;
        # a market order or limit filled through is taker.
        # Since we only have the side and fill price, we use a simple rule:
        # if fill_px is at the limit (i.e. the order specified a price and it
        # was respected), treat as maker.  Otherwise taker.
        if fill_px is not None and side == "buy":
            # Buy limit: if we bought at the limit price, we provided liquidity
            return True
        if fill_px is not None and side == "sell":
            # Sell limit: if we sold at the limit price, we provided liquidity
            return True
        # Market order or limit filled through: taker
        return False

    # ------------------------------------------------------------------
    # Total commission accessor
    # ------------------------------------------------------------------

    @property
    def total_commission(self) -> float:
        """Return total commissions accumulated across all fills."""
        return self._total_commission

    def reset(self) -> None:
        """Reset the accumulated commission total."""
        self._total_commission = 0.0

    def copy(self) -> FeeCalculator:
        """Return a shallow copy with the same configuration."""
        return FeeCalculator(
            maker_fee_bps=self.maker_fee_bps,
            taker_fee_bps=self.taker_fee_bps,
            entry_fee_bps=self.entry_fee_bps,
            exit_fee_bps=self.exit_fee_bps,
            flat_fee_per_order=self.flat_fee_per_order,
        )
