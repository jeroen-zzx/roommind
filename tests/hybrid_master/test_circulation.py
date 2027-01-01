"""Circulation TRVs for the heat pump (hybrid_master/circulation.py and the manager)."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock

import pytest

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.circulation import (
    CirculationState,
    TrvFlow,
    evaluate_circulation,
    read_trv_flow,
    release_all,
)
from custom_components.roommind.hybrid_master.models import CirculationConfig

T0 = datetime(2026, 12, 4, 8, 0)
# Placeholder entity ids only.
HALL = "climate.hall_trv"
BATH = "climate.bath_trv"
STUDY = "climate.study_trv"
BED = "climate.bedroom_trv"
KIDS = "climate.kids_trv"
MASTER = "climate.master_thermostat"
CFG = CirculationConfig(open_delay_minutes=5, close_delay_minutes=5, min_open=2)


def _flow(eid: str, *, open_: bool = False, available: bool = True, sp: float = 17.0) -> TrvFlow:
    return TrvFlow(entity_id=eid, available=available, open=open_, setpoint=sp, hvac_mode="heat", max_setpoint=30.0)


def _cands(**overrides: TrvFlow) -> list[TrvFlow]:
    flows = {HALL: _flow(HALL), BATH: _flow(BATH), STUDY: _flow(STUDY)}
    flows.update(overrides)
    return list(flows.values())


def _run(state, minute, candidates, monitored, cfg=CFG):
    return evaluate_circulation(state, cfg, T0 + timedelta(minutes=minute), candidates, monitored)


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


def test_opens_two_when_nothing_is_open_after_the_delay():
    state = CirculationState()
    assert _run(state, 0, _cands(), [_flow(BED)]).reason == "waiting_for_flow"
    action = _run(state, 5, _cands(), [_flow(BED)])
    assert action.opens == [(HALL, 30.0), (BATH, 30.0)]
    assert set(state.held) == {HALL, BATH}
    assert state.held[HALL].restore_setpoint == 17.0


def test_one_room_heating_needs_one_circulation_trv():
    state = CirculationState()
    _run(state, 0, _cands(), [_flow(BED, open_=True)])
    action = _run(state, 5, _cands(), [_flow(BED, open_=True)])
    assert action.opens == [(HALL, 30.0)]


def test_releases_newest_first_when_rooms_open():
    state = CirculationState()
    _run(state, 0, _cands(), [])
    _run(state, 5, _cands(), [])
    held = _cands(**{HALL: _flow(HALL, sp=30.0), BATH: _flow(BATH, sp=30.0)})
    # One room opens: one circulation TRV is enough, but only after the close delay.
    assert _run(state, 6, held, [_flow(BED, open_=True)]).reason == "holding_until_flow_stable"
    one = _run(state, 11, held, [_flow(BED, open_=True)])
    assert len(one.releases) == 1 and set(state.held) == {HALL}
    # Two rooms open: the last one goes as well.
    _run(state, 12, held, [_flow(BED, open_=True), _flow(KIDS, open_=True)])
    last = _run(state, 17, held, [_flow(BED, open_=True), _flow(KIDS, open_=True)])
    assert last.releases == [(HALL, 17.0, "heat")]
    assert not state.held


def test_no_circulation_needed_while_two_rooms_heat():
    action = _run(CirculationState(), 30, _cands(), [_flow(BED, open_=True), _flow(KIDS, open_=True)])
    assert action.reason == "flow_ok" and not action.opens


def test_a_circulation_trv_open_by_itself_counts_as_open():
    state = CirculationState()
    action = _run(state, 5, _cands(**{HALL: _flow(HALL, open_=True)}), [])
    _ = action
    action = _run(state, 10, _cands(**{HALL: _flow(HALL, open_=True)}), [])
    assert [eid for eid, _ in action.opens] == [BATH]


def test_unavailable_held_trv_is_replaced_without_delay():
    state = CirculationState()
    _run(state, 0, _cands(), [])
    _run(state, 5, _cands(), [])
    action = _run(state, 6, _cands(**{HALL: _flow(HALL, available=False), BATH: _flow(BATH, sp=30.0)}), [])
    assert action.opens == [(STUDY, 30.0)]
    assert set(state.held) == {BATH, STUDY}


def test_not_enough_candidates_is_reported():
    cfg = CirculationConfig(open_delay_minutes=0, min_open=2)
    action = _run(CirculationState(), 0, [_flow(HALL)], [], cfg)
    assert action.opens == [(HALL, 30.0)] and action.reason == "not_enough_candidates"


def test_setpoint_changed_by_someone_else_is_not_restored():
    cfg = CirculationConfig(open_delay_minutes=0, min_open=1)
    state = CirculationState()
    _run(state, 0, [_flow(HALL)], [], cfg)
    assert _run(state, 1, [_flow(HALL, sp=17.0)], [], cfg).reason == "holding_open"  # report delay
    taken = _run(state, 2, [_flow(HALL, sp=21.0)], [_flow(BED, open_=True)], cfg)
    assert taken.releases == [(HALL, None, None)]


def test_open_minutes_are_counted_per_day_and_release_all():
    state = CirculationState()
    _run(state, 0, _cands(), [])
    _run(state, 5, _cands(), [])
    _run(state, 15, _cands(**{HALL: _flow(HALL, sp=30.0), BATH: _flow(BATH, sp=30.0)}), [])
    assert state.open_seconds_today == pytest.approx(600)
    action = release_all(state)
    assert action is not None and {r[0] for r in action.releases} == {HALL, BATH}
    assert release_all(state) is None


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


ROOMS = {"hall": {"devices": [{"entity_id": HALL, "type": "trv"}]}}
LIVE = {"hall": {"current_temp": 18.0, "heat_target": 17.0}}


def _cfg(**kw) -> HybridMasterConfig:
    raw = {
        "enabled": True,
        "master_thermostat": MASTER,
        "demand_groups": [{"name": "rooms", "delta": 0.5, "trvs": [BED, HALL]}],
        "circulation": {"open_delay_minutes": 0, "close_delay_minutes": 0, "min_open": 1},
    }
    raw.update(kw)
    return HybridMasterConfig.from_dict(raw)


@pytest.mark.asyncio
async def test_manager_opens_circulation_trv_and_leaves_it_out_of_demand():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle", "max_temp": 30})
    manager = HybridMasterManager(hass, _cfg())
    decision = await manager.async_evaluate_and_apply(now=T0, rooms=ROOMS, room_states=LIVE)
    hass.services.async_call.assert_any_call(
        "climate", "set_temperature", {"entity_id": HALL, "temperature": 30.0}, blocking=False, context=ANY
    )
    assert decision.metadata["circulation_entities"] == [HALL]
    # Held open at 30 °C, it must not count as a room asking for heat.
    hass.states.get(HALL).attributes["temperature"] = 30.0
    second = await manager.async_evaluate_and_apply(now=T0 + timedelta(minutes=1), rooms=ROOMS, room_states=LIVE)
    assert HALL not in second.demanding_entities
    assert not second.active


@pytest.mark.asyncio
async def test_manager_hands_back_when_switched_off_and_writes_nothing_in_dry_run():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle"})
    manager = HybridMasterManager(hass, _cfg())
    await manager.async_evaluate_and_apply(now=T0, rooms=ROOMS, room_states=LIVE)
    manager.config = _cfg(enabled=False)
    hass.services.async_call.reset_mock()
    await manager.async_evaluate_and_apply(
        now=T0 + timedelta(minutes=1), rooms=ROOMS, room_states=LIVE, climate_control_active=False
    )
    hass.services.async_call.assert_any_call(
        "climate", "set_temperature", {"entity_id": HALL, "temperature": 17.0}, blocking=False, context=ANY
    )

    dry = HybridMasterManager(_hass({"temperature": 17.0, "current_temperature": 18.0}), _cfg(dry_run=True))
    decision = await dry.async_evaluate_and_apply(now=T0, rooms=ROOMS, room_states=LIVE)
    assert decision.metadata["circulation_entities"] == [HALL]
    dry.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_boiler_only_needs_no_circulation():
    hass = _hass({"temperature": 17.0, "current_temperature": 18.0, "hvac_action": "idle"})
    decision = await HybridMasterManager(hass, _cfg(system_mode="boiler_only")).async_evaluate_and_apply(
        now=T0, rooms=ROOMS, room_states=LIVE
    )
    assert decision.metadata["circulation_entities"] == []
    hass.services.async_call.assert_not_called()
