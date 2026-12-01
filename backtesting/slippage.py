"""Slippage modeling for the backtesting engine.

``SlippageModel`` captures the difference between the expected execution price
and the actual fill price in a simulated order.  The model is intentionally
conservative: slippage is always modeled as a small adverse movement, never as
favorable slippage that would imply the strategy benefits from worst-case fills.

Slippage conventions
--------------------
- Slippage is expressed in basis points (bps) of the notional, applied as a
  percentage markup (for buys) or markdown (for sells) relative to the
  theoretical execution price.
- The model is deterministic given a seed; no randomness is introduced during
  simulation to avoid non-reproducible results.
- Slippage is applied *after* the fill price is determined (e.g. after the
  next-bar-open price is selected) and *before* the FillEvent is produced.
- maker/taker slippage differences are supported but not required; the default
  model uses a single rate.
- Slippage is not applied to limit orders that fill at the limit price, since
  the fill price is explicitly the limit price.

Security boundaries
-------------------
- No exchange interaction.
- No credential involvement.
- Slippage modeling is purely internal and deterministic.
- Conservative assumptions: slippage always slightly adverse; never claim
  favorable slippage.
"""

from __future__ import annotations

from typing import Any


class SlippageModel:
    """Deterministic slippage model for simulated order fills.

    The model applies a fixed basis-point rate to the notional of market
    orders to model the expected adverse price movement between signal
    generation and execution.

    Parameters
    ----------
    basis_points : int, optional
        Slippage rate in basis points.  1 bps = 0.01%.  Defaults to 10 bps
        (0.10%), a conservative assumption for major perpetual CEXes.
    maker_bps : int | None, optional
        Maker-specific slippage in bps.  If ``None``, ``basis_points`` is
        used for both maker and taker.  Defaults to ``None``.
    taker_bps : int | None, optional
        Taker-specific slippage in bps.  If ``None``, ``basis_points`` is
        used for both.  Defaults to ``None``.
    """

    # Conservative default: 10 bps slippage for major perpetual CEXes
    DEFAULT_BASIS_POINTS = 10
    DEFAULT_MAKER_BPS = None  # use basis_points
    DEFAULT_TAKER_BPS = None  # use basis_points

    def __init__(
        self,
        *,
        basis_points: int = DEFAULT_BASIS_POINTS,
        maker_bps: int | None = DEFAULT_MAKER_BPS,
        taker_bps: int | None = DEFAULT_TAKER_BPS,
    ) -> None:
        self._basis_points = int(basis_points)
        self.maker_bps = int(maker_bps) if maker_bps is not None else None
        self.taker_bps = int(taker_bps) if taker_bps is not None else None

    # ------------------------------------------------------------------
    # Apply slippage to a fill price
    # ------------------------------------------------------------------

    def apply_slip(
        self,
        fill_px: float,
        side: str,  # "buy" or "sell"
        quantity: float,
    ) -> float:
        """Apply slippage to a fill price and return the slippage-adjusted price.

        Parameters
        ----------
        fill_px : float
            The theoretical fill price before slippage.
        side : str
            "buy" or "sell" — determines the direction of the price adjustment.
        quantity : float
            The order quantity (base asset amount).

        Returns
        -------
        float
            The slippage-adjusted fill price.  For a buy, the price is
            increased (adverse slippage: you pay more).  For a sell, the
            price is decreased (adverse slippage: you receive less).
        """
        fill_px * quantity
        # Determine the slippage rate in bps for this side
        if side == "buy":
            bps = self._rate_for_side("taker")  # buys are typically taker
        else:
            bps = self._rate_for_side("maker")  # sells can be maker

        # Convert bps to a fraction: bps / 10000
        slip_fraction = bps / 10_000.0

        # Apply adverse slippage: buy -> price up, sell -> price down
        if side == "buy":
            adjusted_px = fill_px * (1.0 + slip_fraction)
        else:
            adjusted_px = fill_px * (1.0 - slip_fraction)

        return round(adjusted_px, 8)  # round to avoid floating-point drift

    def _rate_for_side(self, side: str) -> int:
        """Return the slippage rate in bps for the given side.

        Parameters
        ----------
        side : str
            "maker" or "taker".

        Returns
        -------
        int
            Slippage rate in basis points.
        """
        # Check for side-specific overrides
        if self.maker_bps is not None and side == "maker":
            return self.maker_bps
        if self.taker_bps is not None and side == "taker":
            return self.taker_bps
        # Fall back to the generic basis_points
        return self.basis_points

    # ------------------------------------------------------------------
    # Convenience: apply to an OrderEvent (used by ExecutionSimulator)
    # ------------------------------------------------------------------

    def apply_to_event(self, fill_px: float, order_event: Any) -> float:
        """Apply slippage using information from an OrderEvent.

        Parameters
        ----------
        fill_px : float
            Theoretical fill price before slippage.
        order_event : OrderEvent or compatible
            The order event, used to determine side and quantity.

        Returns
        -------
        float
            Slippage-adjusted fill price.
        """
        side = getattr(order_event, "side", "buy").value if hasattr(order_event, "side") else "buy"
        qty = getattr(order_event, "quantity", 1.0)
        return self.apply_slip(fill_px, side, qty)

    @property
    def basis_points(self) -> int:
        """Return the current basis-point slippage rate."""
        return self._basis_points


# ---------------------------------------------------------------------------
# Convenience constructor: fixed-rate model
# ---------------------------------------------------------------------------

def fixed(basis_points: int | None = None) -> SlippageModel:
    """Create a ``SlippageModel`` with a fixed basis-point rate.

    Parameters
    ----------
    basis_points : int | None
        Slippage in bps.  If ``None``, uses the conservative default of 10 bps.

    Returns
    -------
    SlippageModel
        A configured slippage model instance.
    """
    bp = basis_points if basis_points is not None else SlippageModel.DEFAULT_BASIS_POINTS
    return SlippageModel(basis_points=bp)
