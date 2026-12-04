"""Keep the escalation state across Home Assistant restarts.

Without it, a restart while the master is raised loses which setpoints this layer wrote: the
raised value is then read as the new basis and "back to basis" returns to it. The state is a
few numbers and timestamps, saved in `.storage/<domain>_hybrid_master_state` with Home
Assistant's own Store (saves are coalesced, so a write per cycle is cheap).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .circulation import CirculationState
from .escalation import EscalationState

STATE_VERSION = 1
SAVE_DELAY_SECONDS = 10

_DATETIME_FIELDS = (
    "last_written_at",
    "demand_active_since",
    "demand_cleared_since",
    "home_since",
    "away_since",
    "last_change_at",
)
_FLOAT_FIELDS = ("tado_basis", "last_written_target", "last_target")
_BOOL_FIELDS = ("economic_boost_active", "escalated")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def state_to_dict(state: EscalationState) -> dict[str, Any]:
    """JSON-safe snapshot of the fields worth keeping."""
    data: dict[str, Any] = {name: getattr(state, name) for name in _FLOAT_FIELDS + _BOOL_FIELDS}
    data.update({name: _iso(getattr(state, name)) for name in _DATETIME_FIELDS})
    data["written_targets"] = list(state.written_targets)
    return data


def state_from_dict(raw: Any) -> EscalationState:
    """Rebuild a state from a snapshot; anything missing or malformed gets its default."""
    state = EscalationState()
    if not isinstance(raw, dict):
        return state
    for name in _FLOAT_FIELDS:
        setattr(state, name, _parse_float(raw.get(name)))
    for name in _BOOL_FIELDS:
        setattr(state, name, bool(raw.get(name, False)))
    for name in _DATETIME_FIELDS:
        setattr(state, name, _parse_dt(raw.get(name)))
    written = raw.get("written_targets")
    if isinstance(written, list):
        state.written_targets = [v for v in (_parse_float(x) for x in written) if v is not None]
    return state


_CIRC_DATETIME_FIELDS = ("opened_at", "no_flow_since", "flow_since", "last_tick")
_CIRC_FLOAT_FIELDS = ("restore_setpoint", "forced_setpoint", "open_seconds_today")
_CIRC_STR_FIELDS = ("forced_entity", "restore_hvac_mode")


def circulation_to_dict(state: CirculationState) -> dict[str, Any]:
    """JSON-safe snapshot of the circulation state (which TRV is held open, what to restore)."""
    data: dict[str, Any] = {name: getattr(state, name) for name in _CIRC_FLOAT_FIELDS + _CIRC_STR_FIELDS}
    data.update({name: _iso(getattr(state, name)) for name in _CIRC_DATETIME_FIELDS})
    data["day"] = state.day.isoformat() if state.day else None
    return data


def circulation_from_dict(raw: Any) -> CirculationState:
    """Rebuild the circulation state; anything missing or malformed gets its default."""
    state = CirculationState()
    if not isinstance(raw, dict):
        return state
    for name in _CIRC_FLOAT_FIELDS:
        value = _parse_float(raw.get(name))
        if value is not None or name != "open_seconds_today":
            setattr(state, name, value)
    for name in _CIRC_STR_FIELDS:
        value = raw.get(name)
        setattr(state, name, value if isinstance(value, str) and value else None)
    for name in _CIRC_DATETIME_FIELDS:
        setattr(state, name, _parse_dt(raw.get(name)))
    day = raw.get("day")
    if isinstance(day, str):
        try:
            state.day = date.fromisoformat(day)
        except ValueError:
            state.day = None
    return state


def snapshot(escalation: EscalationState, circulation: CirculationState) -> dict[str, Any]:
    """What is stored: escalation and circulation state."""
    return {"escalation": state_to_dict(escalation), "circulation": circulation_to_dict(circulation)}


def restore(raw: Any) -> tuple[EscalationState, CirculationState]:
    """Inverse of `snapshot`; also reads the earlier format (escalation fields at top level)."""
    if isinstance(raw, dict) and "escalation" in raw:
        return state_from_dict(raw.get("escalation")), circulation_from_dict(raw.get("circulation"))
    return state_from_dict(raw), CirculationState()


class EscalationStateStore:
    """Load once, save (delayed) after each cycle."""

    def __init__(self, hass: Any, domain: str) -> None:
        from homeassistant.helpers.storage import Store

        self._store: Any = Store(hass, STATE_VERSION, f"{domain}_hybrid_master_state")

    async def async_load(self) -> tuple[EscalationState, CirculationState]:
        return restore(await self._store.async_load())

    def schedule_save(self, escalation: EscalationState, circulation: CirculationState) -> None:
        data = snapshot(escalation, circulation)
        self._store.async_delay_save(lambda: data, SAVE_DELAY_SECONDS)
