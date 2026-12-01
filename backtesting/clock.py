"""Deterministic simulation clock for the backtesting engine.

The clock provides a chronological ordering guarantee: events are processed
in strict timestamp order, and the simulation state advances only forward.
There is no randomness, no system time dependence, and no non-deterministic
behavior.  Given identical input data and configuration, the clock produces
identical results across runs.

The key design decision is that the clock operates on epoch-millisecond
timestamps, which are the same unit used by Hyperliquid's candle store and
feature engine.  This ensures point-in-time consistency with the feature
computation layer.
"""

from __future__ import annotations


class SimulationClock:
    """A deterministic, monotonic clock for backtest simulation.

    The clock tracks the current simulation time and validates that no event
    arrives from the future relative to the current simulation state.  It also
    provides a method to advance time in controlled steps, which is useful for
    bar-by-bar backtesting.

    Invariants
    ----------
    - `now_ms` only moves forward; it is never decremented.
    - `advance_to()` must be called with a timestamp >= `now_ms`.
    - All event timestamps are validated against `now_ms` at insertion time.
    """

    def __init__(self, start_ms: int = 0) -> None:
        """Initialize the clock at a starting timestamp.

        Parameters
        ----------
        start_ms : int
        Epoch milliseconds UTC to initialize the simulation.  Defaults to 0.
        """
        self._now_ms: int = int(start_ms)

    # ------------------------------------------------------------------
    # Read-only state
    # ------------------------------------------------------------------

    @property
    def now_ms(self) -> int:
        """Current simulation time in epoch milliseconds UTC."""
        return self._now_ms

    # ------------------------------------------------------------------
    # Time advancement
    # ------------------------------------------------------------------

    def advance_to(self, target_ms: int) -> None:
        """Advance the clock to a target timestamp.

        The clock may only move forward.  Supplying a timestamp earlier than
        the current time raises a :class:`ValueError`.

        Parameters
        ----------
        target_ms : int
            Target epoch milliseconds UTC.  Must be >= `now_ms`.

        Raises
        ------
        ValueError
            If ``target_ms < now_ms``.
        """
        target = int(target_ms)
        if target < self._now_ms:
            raise ValueError(
                f"Cannot advance simulation clock to {target} ms "
                f"before current time {self._now_ms} ms"
            )
        self._now_ms = target

    def advance_by(self, delta_ms: int) -> None:
        """Advance the clock by a delta in milliseconds.

        Parameters
        ----------
        delta_ms : int
            Non-negative milliseconds to advance.  Zero is a no-op.
        """
        if delta_ms < 0:
            raise ValueError("advance_by requires a non-negative delta")
        self.advance_to(self._now_ms + delta_ms)

    # ------------------------------------------------------------------
    # Event-time validation
    # ------------------------------------------------------------------

    def validate_event_timestamp(self, event_ts_ms: int) -> None:
        """Ensure an event's timestamp is not in the future relative to the clock.

        Parameters
        ----------
        event_ts_ms : int
            Epoch milliseconds of the event to validate.

        Raises
        ------
        ValueError
            If ``event_ts_ms > now_ms`` (event would travel into the future).
        """
        if event_ts_ms > self._now_ms:
            raise ValueError(
                f"Event at {event_ts_ms} ms is in the future "
                f"relative to simulation time {self._now_ms} ms"
            )

    # ------------------------------------------------------------------
    # Determinism contract
    # ------------------------------------------------------------------

    def snapshot(self) -> dict[str, int]:
        """Return a serializable snapshot of the clock state.

        Returns
        -------
        dict[str, int]
            ``{"now_ms": <int>}`` — can be used for reproducibility recording.
        """
        return {"now_ms": self._now_ms}

    @classmethod
    def restore(cls, state: dict[str, int]) -> SimulationClock:
        """Restore a clock from a previously taken snapshot.

        Parameters
        ----------
        state : dict[str, int]
            Must contain ``"now_ms"``.

        Returns
        -------
        SimulationClock
            A clock initialized at the saved time.
        """
        return cls(start_ms=state["now_ms"])
