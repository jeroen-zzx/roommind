"""Circulation TRV for the heat pump (hybrid_master/circulation.py and the manager)."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.circulation import (
    CirculationState,
    TrvFlow,
    evaluate_circulation,
    read_trv_flow,
)
from custom_components.roommind.hybrid_master.models import CirculationConfig

T0 = datetime(2026, 12, 4, 8, 0)
# Placeholder entity ids only.
HALL = "climate.hall_trv"
BATH = "climate.bath_trv"
BED = "climate.bedroom_trv"
MASTER = "climate.master_thermostat"
CFG = CirculationConfig(trvs=[HALL, BATH], open_delay_minutes=5, close_delay_minutes=5)


def _flow(eid: str, *, open_: bool = False, available: bool = True, sp: float = 17.0) -> TrvFlow:
    return TrvFlow(entity_id=eid, available=available, open=open_, setpoint=sp, hvac_mode="heat", max_setpoint=30.0)


def _run(state, minute, candidates, monitored):
    return evaluate_circulation(state, CFG, T0 + timedelta(minutes=minute), candidates, monitored)


def test_reading_open_from_hvac_action_or_setpoint():
    heating = SimpleNamespace(state="heat", attributes={"hvac_action": "heating", "temperature": 18})
    idle = SimpleNamespace(
        state="heat", attributes={"hvac_action": "idle", "temperature": 25, "current_temperature": 18}
    )
    no_action = SimpleNamespace(state="heat", attributes={"temperature": 21, "current_temperature": 19, "max_temp": 35})
    assert read_trv_flow("a", heating).open
    assert not read_trv_flow("b", idle).open
    flow = read_trv_flow("c", no_action)
    assert flow.open and flow.max_setpoint == 35
    assert not read_trv_flow("d", None).available


def test_opens_first_candidate_after_delay_without_asking_for_heat():
    state = CirculationState()
    candidates = [_flow(HALL), _flow(BATH)]
    assert _run(state, 0, candidates, [_flow(BED)]).reason == "waiting_for_flow"
    action = _run(state, 5, candidates, [_flow(BED)])
    assert action.open_entity == HALL and action.open_setpoint == 30.0
    assert state.restore_setpoint == 17.0


def test_releases_once_another_radiator_is_open_long_enough():
    state = CirculationState()
    candidates = [_flow(HALL), _flow(BATH)]
    _run(state, 0, candidates, [])
    _run(state, 5, candidates, [])
    held = [_flow(HALL, sp=30.0), _flow(BATH)]
    assert _run(state, 6, held, [_flow(BED, open_=True)]).reason == "holding_until_flow_stable"
    release = _run(state, 11, held, [_flow(BED, open_=True)])
    assert release.release_entity == HALL and release.release_setpoint == 17.0
    assert state.forced_entity is None


def test_no_circulation_needed_while_a_room_heats():
    state = CirculationState()
    action = _run(state, 30, [_flow(HALL)], [_flow(BED, open_=True)])
    assert action.reason == "flow_ok" and action.open_entity is None


def test_unavailable_held_trv_hands_over_to_the_next_without_delay():
    state = CirculationState()
    _run(state, 0, [_flow(HALL), _flow(BATH)], [])
    _run(state, 5, [_flow(HALL), _flow(BATH)], [])
    action = _run(state, 6, [_flow(HALL, available=False), _flow(BATH)], [])
    assert action.open_entity == BATH


def test_setpoint_changed_by_someone_else_is_not_restored():
    state = CirculationState()
    _run(state, 0, [_flow(HALL)], [])
    _run(state, 5, [_flow(HALL)], [])
    # Report delay: still the old 17.0 -> not taken over.
    assert _run(state, 6, [_flow(HALL, sp=17.0)], []).reason == "holding_open"
    taken = _run(state, 7, [_flow(HALL, sp=21.0)], [])
    assert taken.reason == "taken_over" and taken.release_setpoint is None


def test_open_minutes_are_counted_per_day():
    state = CirculationState()
    _run(state, 0, [_flow(HALL)], [])
    _run(state, 5, [_flow(HALL)], [])
    _run(state, 15, [_flow(HALL, sp=30.0)], [])
    assert state.open_seconds_today == pytest.approx(600)


# --- manager --------------------------------------------------------------------------------


def _hass(hall_attrs: dict) -> SimpleNamespace:
    objs = {
        MASTER: SimpleNamespace(state="heat", attributes={"temperature": 19.0, "current_temperature": 19.5}),
        BED: SimpleNamespace(
            state="heat", attributes={"temperature": 18.0, "current_temperature": 19.0, "hvac_action": "idle"}
        ),
        HALL: SimpleNamespace(state="heat", attributes=hall_attrs),
    }
    return SimpleNamespace(states=SimpleNamespace(get=objs.get), services=SimpleNamespace(async_call=AsyncMock()))


def _cfg(**kw) -> HybridMasterConfig:
    raw = {
        "enabled": True,
        "master_thermostat": MASTER,
        "demand_groups": [{"name": "rooms", "delta": 0.5, "trvs": [BED, HALL]}],
        "circulation": {"trvs": [HALL], "open_delay_minutes": 0, "close_delay_minutes": 0},
    }
    raw.update(kw)
    return HybridMasterConfig.from_dict(raw)


@pytest.mark.asyncio
async def test_manager_opens_circulation_trv_and_leaves_it_out_of_demand():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle", "max_temp": 30})
    manager = HybridMasterManager(hass, _cfg())
    decision = await manager.async_evaluate_and_apply(now=T0)
    hass.services.async_call.assert_any_call(
        "climate", "set_temperature", {"entity_id": HALL, "temperature": 30.0}, blocking=False
    )
    assert decision.metadata["circulation_entity"] == HALL
    # Held open at 30 °C, it must not count as a room asking for heat.
    hass.states.get(HALL).attributes["temperature"] = 30.0
    second = await manager.async_evaluate_and_apply(now=T0 + timedelta(minutes=1))
    assert HALL not in second.demanding_entities
    assert not second.active


@pytest.mark.asyncio
async def test_manager_hands_back_when_switched_off_and_writes_nothing_in_dry_run():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle"})
    manager = HybridMasterManager(hass, _cfg())
    await manager.async_evaluate_and_apply(now=T0)
    manager.config = _cfg(enabled=False)
    hass.services.async_call.reset_mock()
    await manager.async_evaluate_and_apply(now=T0 + timedelta(minutes=1))
    hass.services.async_call.assert_any_call(
        "climate", "set_temperature", {"entity_id": HALL, "temperature": 17.0}, blocking=False
    )

    dry = HybridMasterManager(_hass({"temperature": 17.0, "current_temperature": 18.0}), _cfg(dry_run=True))
    decision = await dry.async_evaluate_and_apply(now=T0)
    assert decision.metadata["circulation_entity"] == HALL
    dry.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_boiler_only_needs_no_circulation():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle"})
    decision = await HybridMasterManager(hass, _cfg(system_mode="boiler_only")).async_evaluate_and_apply(now=T0)
    assert decision.metadata["circulation_entity"] is None
    hass.services.async_call.assert_not_called()
