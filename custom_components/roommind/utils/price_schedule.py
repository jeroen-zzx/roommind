"""Prices published as a day schedule (fork extension, hook in price_utils.py).

The "Energy price schedule" sensor of the ENTSO-E Energy Prices integration holds whole days as
``schedule_days: {"today": {"date": …, "status": …, "intervals": [[start, end, price], …]},
"tomorrow": {…}}``. This turns it into the list of ``{"start", "end", "value"}`` items RoomMind
reads.

The price sensors of the same integration are deliberately not read: their ``prices_today``
stops after ten points (``truncated: true``), and levels ranked over half a day are wrong.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

SCHEDULE_ATTRIBUTE = "schedule_days"


def schedule_rows(attributes: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every interval of the days in ``schedule_days``; empty when there is none."""
    days = attributes.get(SCHEDULE_ATTRIBUTE)
    if not isinstance(days, Mapping):
        return []
    rows: list[dict[str, Any]] = []
    for day in days.values():
        intervals = day.get("intervals") if isinstance(day, Mapping) else None
        if not isinstance(intervals, list | tuple):
            continue
        for item in intervals:
            if isinstance(item, list | tuple) and len(item) == 3:
                rows.append({"start": item[0], "end": item[1], "value": item[2]})
    return rows
