"""Paper trading health monitoring.

System health reporting, data ingestion health, strategy execution status,
signal/order/fill counts, risk alerts, error logs.

Security: No wallet, keys, signing, or order submission.
"""

from __future__ import annotations

from typing import Any


class PaperTradingHealthMonitor:
    """Health monitoring for paper trading simulation."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self._health_events: list[dict[str, Any]] = []
        self._errors: list[dict[str, Any]] = []
        self._last_update_ms: int | None = None
        self._strategy_status: dict[str, str] = {}
        self._signal_counts: dict[str, int] = {}
        self._order_counts: dict[str, int] = {"created": 0, "filled": 0, "rejected": 0}

    def record_health_event(
        self, event_type: str, severity: str, message: str, timestamp_ms: int
    ) -> None:
        """Record a health event."""
        self._health_events.append({
            "event_type": event_type,
            "severity": severity,
            "message": message,
            "timestamp_ms": timestamp_ms,
        })

    def record_error(self, error_type: str, message: str, timestamp_ms: int) -> None:
        """Record an error."""
        self._errors.append({
            "error_type": error_type,
            "message": message,
            "timestamp_ms": timestamp_ms,
        })

    def update_last_update(self, timestamp_ms: int) -> None:
        """Update last successful update timestamp."""
        self._last_update_ms = timestamp_ms

    def set_strategy_status(self, strategy_name: str, status: str) -> None:
        """Set strategy execution status."""
        self._strategy_status[strategy_name] = status

    def increment_signal_count(self, strategy_name: str) -> None:
        """Increment signal count for a strategy."""
        self._signal_counts[strategy_name] = self._signal_counts.get(strategy_name, 0) + 1

    def set_order_counts(self, created: int, filled: int, rejected: int) -> None:
        """Set order counts."""
        self._order_counts = {"created": created, "filled": filled, "rejected": rejected}

    def get_health_report(self) -> dict[str, Any]:
        """Generate a health report."""
        return {
            "session_id": self.session_id,
            "last_update_ms": self._last_update_ms,
            "health_event_count": len(self._health_events),
            "error_count": len(self._errors),
            "strategy_status": dict(self._strategy_status),
            "signal_counts": dict(self._signal_counts),
            "order_counts": dict(self._order_counts),
            "recent_errors": self._errors[-10:],
            "recent_health_events": self._health_events[-10:],
        }

    def get_status(self) -> dict[str, Any]:
        """Get current health status summary."""
        return {
            "healthy": len(self._errors) == 0,
            "error_count": len(self._errors),
            "health_event_count": len(self._health_events),
            "last_update_ms": self._last_update_ms,
        }
