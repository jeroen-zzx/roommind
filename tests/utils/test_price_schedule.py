"""Prices as a day schedule (fork extension, utils/price_schedule.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.roommind.utils.price_utils import parse_price_forecast, signal_from_state


def _schedule_day(first_hour: int, prices: list[float]) -> dict:
    start = datetime(2026, 12, 28, 23, tzinfo=UTC) + timedelta(hours=first_hour)
    quarter = timedelta(minutes=15)
    intervals = [
        [(start + i * quarter).isoformat(), (start + (i + 1) * quarter).isoformat(), prices[i // 4]]
        for i in range(4 * len(prices))
    ]
    return {"date": "2026-12-29", "status": "complete", "intervals": intervals}


def test_a_day_schedule_is_a_forecast():
    today = [0.03] * 6 + [0.09] * 10 + [0.14] * 8
    now = datetime(2026, 12, 29, 12, 30, tzinfo=UTC).timestamp()
    attributes = {"schedule_days": {"today": _schedule_day(0, today), "tomorrow": _schedule_day(24, [0.02] * 24)}}
    signal = signal_from_state("sensor", "0.09", attributes, now)
    assert signal is not None and len(signal.slots) == 48
    assert signal.price_at(now) == pytest.approx(0.09)
    assert signal.forecast_hours() == pytest.approx(34.5)
    night = datetime(2026, 12, 29, 2, tzinfo=UTC).timestamp()
    only_today = signal_from_state("sensor", "0.03", {"schedule_days": {"today": _schedule_day(0, today)}}, night)
    assert only_today is not None and only_today.current_level == "cheap"
    # Cheap, but no expensive hour within the look-ahead: no charging yet
    assert only_today.direction_at(night) == 0


@pytest.mark.parametrize(
    "days", [None, [], {"today": None}, {"today": {"intervals": "x"}}, {"today": {"intervals": [[1]]}}]
)
def test_a_malformed_day_schedule_is_no_forecast(days):
    assert parse_price_forecast({"schedule_days": days}) == []


def test_a_truncated_price_list_is_not_read():
    """Ten of 24 hours: levels over them would be wrong, the price history is better."""
    attributes = {"prices_today": {"start": ["2026-12-28T23:00Z"], "value": [0.06], "truncated": True}}
    assert parse_price_forecast(attributes) == []
