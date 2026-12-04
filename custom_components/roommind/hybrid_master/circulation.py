"""Circulation TRV: keep at least one radiator open for the heat pump.

A heat pump (hybrid or heat pump only) needs water flow. When no radiator is open, one of the
configured circulation TRVs is opened fully (setpoint to its maximum). It does not ask for heat:
it is left out of the demand evaluation while it is held open. When another radiator has been
open for the close delay, the circulation TRV gets its own setpoint back.

A TRV counts as open when it reports `hvac_action: heating`; TRVs without `hvac_action` count
as open while their setpoint is above the room temperature. Pure logic; the manager applies it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .models import CirculationConfig

_UNAVAILABLE = {"unavailable", "unknown", "none", ""}
_OPEN_ACTIONS = {"heating", "preheating"}
_CLOSED_ACTIONS = {"idle", "off", "cooling", "drying", "fan"}
# Without hvac_action: open while the setpoint is this much above the measured temperature.
_FALLBACK_OPEN_MARGIN = 0.3
DEFAULT_MAX_SETPOINT = 30.0


@dataclass
class TrvFlow:
    """What one TRV looks like right now."""

    entity_id: str
    available: bool
    open: bool
    setpoint: float | None = None
    hvac_mode: str | None = None
    max_setpoint: float = DEFAULT_MAX_SETPOINT


@dataclass
class CirculationState:
    """Survives restarts (persistence.py): which TRV is held open and what it had before."""

    forced_entity: str | None = None
    restore_setpoint: float | None = None
    restore_hvac_mode: str | None = None
    forced_setpoint: float | None = None
    opened_at: datetime | None = None
    no_flow_since: datetime | None = None
    flow_since: datetime | None = None
    open_seconds_today: float = 0.0
    day: date | None = None
    last_tick: datetime | None = None


@dataclass
class CirculationAction:
    """What the manager should do this cycle."""

    open_entity: str | None = None
    open_setpoint: float | None = None
    release_entity: str | None = None
    release_setpoint: float | None = None
    release_hvac_mode: str | None = None
    reason: str = "idle"
    others_open: list[str] = field(default_factory=list)


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def read_trv_flow(entity_id: str, state: Any) -> TrvFlow:
    """Build a TrvFlow from a Home Assistant state object (or None)."""
    raw_state = str(getattr(state, "state", "")).lower() if state is not None else ""
    if state is None or raw_state in _UNAVAILABLE:
        return TrvFlow(entity_id=entity_id, available=False, open=False)
    attrs = getattr(state, "attributes", {}) or {}
    setpoint = _float(attrs.get("temperature"))
    current = _float(attrs.get("current_temperature"))
    action = str(attrs.get("hvac_action") or "").lower()
    if action in _OPEN_ACTIONS:
        is_open = True
    elif action in _CLOSED_ACTIONS or raw_state == "off":
        is_open = False
    else:
        is_open = setpoint is not None and current is not None and setpoint > current + _FALLBACK_OPEN_MARGIN
    return TrvFlow(
        entity_id=entity_id,
        available=True,
        open=is_open,
        setpoint=setpoint,
        hvac_mode=raw_state,
        max_setpoint=_float(attrs.get("max_temp")) or DEFAULT_MAX_SETPOINT,
    )


def _account_open_time(state: CirculationState, now: datetime) -> None:
    """Add the time since the last cycle to today's open time (reset at midnight)."""
    today = now.date()
    if state.day != today:
        state.day = today
        state.open_seconds_today = 0.0
        state.last_tick = None
    if state.forced_entity and state.last_tick is not None and now > state.last_tick:
        start = max(state.last_tick, datetime.combine(today, datetime.min.time(), tzinfo=now.tzinfo))
        state.open_seconds_today += (now - start).total_seconds()
    state.last_tick = now


def _release(state: CirculationState, reason: str) -> CirculationAction:
    action = CirculationAction(
        release_entity=state.forced_entity,
        release_setpoint=state.restore_setpoint,
        release_hvac_mode=state.restore_hvac_mode,
        reason=reason,
    )
    state.forced_entity = None
    state.restore_setpoint = None
    state.restore_hvac_mode = None
    state.forced_setpoint = None
    state.opened_at = None
    state.flow_since = None
    return action


def release_now(state: CirculationState, reason: str = "released") -> CirculationAction | None:
    """Hand the held TRV back at once (layer switched off, boiler only, ...)."""
    return _release(state, reason) if state.forced_entity else None


def evaluate_circulation(
    state: CirculationState,
    cfg: CirculationConfig,
    now: datetime,
    candidates: Iterable[TrvFlow],
    monitored: Iterable[TrvFlow],
) -> CirculationAction:
    """Decide whether a circulation TRV must be opened, kept or released.

    `candidates`: the configured circulation TRVs, in order of preference.
    `monitored`: every other radiator that can carry flow (demand groups, master zone).
    """
    _account_open_time(state, now)
    candidate_list = list(candidates)
    by_id: Mapping[str, TrvFlow] = {c.entity_id: c for c in candidate_list}
    others = [
        t.entity_id
        for t in [*monitored, *candidate_list]
        if t.available and t.open and t.entity_id != state.forced_entity
    ]

    if state.forced_entity:
        forced = by_id.get(state.forced_entity)
        # Someone set a third setpoint (TRV schedule, manual): it is no longer ours to restore.
        # Still showing the old value is not that: TRVs report a new setpoint with some delay.
        if forced is not None and forced.available and state.forced_setpoint is not None:
            sp = forced.setpoint
            if (
                sp is not None
                and abs(sp - state.forced_setpoint) > 0.25
                and (state.restore_setpoint is None or abs(sp - state.restore_setpoint) > 0.25)
            ):
                state.restore_setpoint = None
                state.restore_hvac_mode = None
                return _with_others(_release(state, "taken_over"), others)
        if forced is None or not forced.available:
            # Gone or unavailable: the next candidate takes over below, without a new delay.
            _release(state, "unavailable")
            state.no_flow_since = now - timedelta(minutes=max(0, cfg.open_delay_minutes))
        elif others:
            state.flow_since = state.flow_since or now
            if now - state.flow_since >= timedelta(minutes=max(0, cfg.close_delay_minutes)):
                return _with_others(_release(state, "other_radiator_open"), others)
            return CirculationAction(reason="holding_until_flow_stable", others_open=others)
        else:
            state.flow_since = None
            return CirculationAction(reason="holding_open", others_open=others)

    if others:
        state.no_flow_since = None
        return CirculationAction(reason="flow_ok", others_open=others)

    state.no_flow_since = state.no_flow_since or now
    if now - state.no_flow_since < timedelta(minutes=max(0, cfg.open_delay_minutes)):
        return CirculationAction(reason="waiting_for_flow")

    for candidate in candidate_list:
        if not candidate.available:
            continue
        target = candidate.max_setpoint
        state.forced_entity = candidate.entity_id
        state.restore_setpoint = candidate.setpoint
        state.restore_hvac_mode = candidate.hvac_mode
        state.forced_setpoint = target
        state.opened_at = now
        state.flow_since = None
        state.no_flow_since = None
        return CirculationAction(open_entity=candidate.entity_id, open_setpoint=target, reason="no_flow")
    return CirculationAction(reason="no_candidate_available")


def _with_others(action: CirculationAction, others: list[str]) -> CirculationAction:
    action.others_open = others
    return action
