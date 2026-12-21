"""The master thermostat's schedule from its RoomMind room (basis room, fork extension)."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock

import pytest

from custom_components.roommind.const import DOMAIN, OVERRIDE_CUSTOM
from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.escalation import (
    EscalationContext,
    EscalationState,
    evaluate_escalation,
)
from custom_components.roommind.hybrid_master.models import EconomicBoostConfig, EscalationConfig
from custom_components.roommind.hybrid_master.schema import (
    HybridMasterSettingsError,
    normalize_hybrid_master_settings,
)
from custom_components.roommind.hybrid_master.storage import serialize_hybrid_master_config

T0 = datetime(2026, 12, 21, 8, 0)
# Placeholder entity ids and areas only.
MASTER = "climate.master_thermostat"
ZONE_TRV = "climate.living_trv"
ROOM_TRV = "climate.bedroom_trv"
LIVING = "living_room"
BEDROOM = "bedroom"


# --- escalation -----------------------------------------------------------------------------


def _ctx(minute: float, **kw) -> EscalationContext:
    base = {
        "now": T0 + timedelta(minutes=minute),
        "system_mode": "boiler_only",
        "has_demand": False,
        "highest_secondary_target": None,
        "current_master_setpoint": 17.0,
        "outdoor_temp": 5.0,
        "season": "winter",
        "is_home": True,
        "escalation_cfg": EscalationConfig(
            debounce_start_minutes=0, presence_home_delay_minutes=0, presence_away_delay_minutes=5, min_change_minutes=0
        ),
        "economic_cfg": EconomicBoostConfig(),
        "scheduled_basis": 21.0,
    }
    base.update(kw)
    return EscalationContext(**base)


def test_the_room_target_is_the_basis_and_the_master_is_kept_on_it():
    state = EscalationState()
    result = evaluate_escalation(state, _ctx(0))
    assert result.reason == "idle"
    assert result.tado_basis == 21.0 and result.master_target == 21.0


def test_the_master_setpoint_does_not_become_the_basis_with_a_basis_room():
    state = EscalationState()
    evaluate_escalation(state, _ctx(0, current_master_setpoint=23.0))
    assert state.tado_basis == 21.0


def test_without_a_basis_room_idle_writes_nothing():
    result = evaluate_escalation(EscalationState(), _ctx(0, scheduled_basis=None))
    assert result.master_target is None and result.tado_basis == 17.0


def test_demand_raises_above_the_room_target():
    state = EscalationState()
    result = evaluate_escalation(state, _ctx(0, has_demand=True, highest_secondary_target=22.0))
    assert result.active and result.master_target == 21.5 and result.hold_master_zone_trvs
    assert result.tado_basis == 21.0


def test_away_uses_the_room_away_temperature_once_debounced():
    state = EscalationState()
    kw = {"is_home": False, "scheduled_away_basis": 17.0}
    early = evaluate_escalation(state, _ctx(0, **kw))
    assert early.master_target == 21.0  # away not yet debounced
    away = evaluate_escalation(state, _ctx(6, **kw))
    assert away.reason == "away_reset" and away.master_target == 17.0


# --- manager --------------------------------------------------------------------------------


class _Store:
    def __init__(self, rooms: dict[str, dict]) -> None:
        self.rooms = rooms
        self.async_update_room = AsyncMock()

    def get_room(self, area_id: str) -> dict | None:
        return self.rooms.get(area_id)


def _setup(dry_run: bool = False, master_sp: float = 21.0):
    objs = {
        MASTER: SimpleNamespace(state="heat", attributes={"temperature": master_sp, "current_temperature": 20.0}),
        ZONE_TRV: SimpleNamespace(state="heat", attributes={"temperature": 21.0, "current_temperature": 20.0}),
        ROOM_TRV: SimpleNamespace(state="heat", attributes={"temperature": 18.0, "current_temperature": 18.0}),
    }
    rooms = {
        LIVING: {"area_id": LIVING, "devices": [], "climate_mode": "heat_only", "away_heat": 17.0},
        BEDROOM: {"area_id": BEDROOM, "devices": [{"entity_id": ROOM_TRV, "type": "trv"}]},
    }
    store = _Store(rooms)
    hass = SimpleNamespace(
        states=SimpleNamespace(get=objs.get),
        services=SimpleNamespace(async_call=AsyncMock()),
        data={DOMAIN: {"store": store}},
    )
    cfg = HybridMasterConfig.from_dict(
        {
            "enabled": True,
            "dry_run": dry_run,
            "master_thermostat": MASTER,
            "master_zone_trvs": [ZONE_TRV],
            "basis_room": LIVING,
            "escalation": {"debounce_start_minutes": 0, "presence_home_delay_minutes": 0},
            "system_mode": "boiler_only",
        }
    )
    return HybridMasterManager(hass, cfg), hass, objs, store, rooms


def _states(living_heat: float | None = 21.0, **living) -> dict[str, dict]:
    return {
        LIVING: {"heat_target": living_heat, "cool_target": None, "override_active": False, **living},
        BEDROOM: {"heat_target": 18.0, "mode": "idle", "heating_power": 0},
    }


async def _cycle(manager, minute: float, rooms, room_states):
    return await manager.async_evaluate_and_apply(
        now=T0 + timedelta(minutes=minute), rooms=rooms, room_states=room_states
    )


@pytest.mark.asyncio
async def test_a_schedule_step_is_written_to_the_master():
    manager, hass, objs, store, rooms = _setup(master_sp=19.0)
    decision = await _cycle(manager, 0, rooms, _states(22.0))
    assert decision.tado_basis == 22.0 and decision.master_target == 22.0
    assert decision.metadata["basis_source"] == "room"
    hass.services.async_call.assert_any_call(
        "climate", "set_temperature", {"entity_id": MASTER, "temperature": 22.0}, blocking=False, context=ANY
    )
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_a_fractional_room_target_is_rounded_to_the_thermostat_step():
    manager, _hass, _objs, _store, rooms = _setup()
    decision = await _cycle(manager, 0, rooms, _states(20.3))
    assert decision.tado_basis == 20.5


@pytest.mark.asyncio
async def test_a_dial_on_the_master_becomes_an_override_on_its_room():
    manager, _hass, objs, store, rooms = _setup(master_sp=21.0)
    await _cycle(manager, 0, rooms, _states(21.0))
    objs[MASTER].attributes["temperature"] = 23.0  # someone turns the dial
    decision = await _cycle(manager, 1, rooms, _states(21.0))
    assert decision.tado_basis == 23.0
    store.async_update_room.assert_awaited_once()
    area, changes = store.async_update_room.await_args.args
    assert area == LIVING
    assert changes["override_heat"] == 23.0 and changes["override_cool"] is None
    assert changes["override_type"] == OVERRIDE_CUSTOM


@pytest.mark.asyncio
async def test_the_first_cycle_never_reads_a_dial():
    """After a restart the master can show anything: that is no dial."""
    manager, _hass, _objs, store, rooms = _setup(master_sp=23.0)
    decision = await _cycle(manager, 0, rooms, _states(21.0))
    assert decision.tado_basis == 21.0
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_the_echo_of_an_own_write_is_no_dial():
    manager, _hass, objs, store, rooms = _setup(master_sp=19.0)
    await _cycle(manager, 0, rooms, _states(22.0))  # sends 22
    await _cycle(manager, 1, rooms, _states(22.0))  # master still shows 19
    # The schedule steps back while the master only now reports the 22 sent earlier.
    objs[MASTER].attributes["temperature"] = 22.0
    decision = await _cycle(manager, 2, rooms, _states(20.0))
    assert decision.tado_basis == 20.0
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_dry_run_never_sets_an_override():
    manager, _hass, objs, store, rooms = _setup(dry_run=True)
    await _cycle(manager, 0, rooms, _states(21.0))
    objs[MASTER].attributes["temperature"] = 23.0
    await _cycle(manager, 1, rooms, _states(21.0))
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_without_a_room_target_the_master_setpoint_is_the_basis_again():
    manager, _hass, _objs, _store, rooms = _setup(master_sp=19.0)
    decision = await _cycle(manager, 0, rooms, _states(None))
    assert decision.tado_basis == 19.0 and decision.master_target is None
    assert decision.metadata["basis_source"] == "master"


@pytest.mark.asyncio
async def test_the_basis_room_never_asks_for_a_raise():
    manager, _hass, _objs, _store, rooms = _setup()
    rooms[LIVING]["devices"] = [{"entity_id": "climate.other_trv", "type": "trv"}]
    states = _states(21.0, mode="heating", heating_power=100, current_temp=18.0)
    decision = await _cycle(manager, 0, rooms, states)
    assert not decision.active and decision.reason == "idle"


@pytest.mark.asyncio
async def test_away_uses_the_room_away_temperature():
    manager, _hass, objs, _store, rooms = _setup()
    manager.config.presence_entity = "input_boolean.home"
    manager.config.escalation.presence_away_delay_minutes = 0
    objs["input_boolean.home"] = SimpleNamespace(state="off", attributes={})
    decision = await _cycle(manager, 0, rooms, _states(21.0))
    assert decision.reason == "away_reset" and decision.master_target == 17.0


# --- settings -------------------------------------------------------------------------------


def test_the_basis_room_is_stored():
    raw = {"enabled": True, "master_thermostat": MASTER, "basis_room": LIVING}
    normalized = normalize_hybrid_master_settings(raw, rooms={LIVING: {"area_id": LIVING, "devices": []}})
    assert normalized["basis_room"] == LIVING
    assert serialize_hybrid_master_config(HybridMasterConfig.from_dict({}))["basis_room"] is None


@pytest.mark.parametrize("rooms", [{}, {LIVING: {"area_id": LIVING, "devices": [], "is_outdoor": True}}])
def test_the_basis_room_must_be_an_indoor_room(rooms):
    raw = {"enabled": True, "master_thermostat": MASTER, "basis_room": LIVING}
    with pytest.raises(HybridMasterSettingsError) as err:
        normalize_hybrid_master_settings(raw, rooms=rooms)
    assert err.value.code == "invalid_basis_room"


def test_an_empty_basis_room_means_none():
    normalized = normalize_hybrid_master_settings({"basis_room": ""}, rooms={})
    assert normalized["basis_room"] is None
