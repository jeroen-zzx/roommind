"""Circulation TRVs that are devices of RoomMind rooms: demand, pinned valves, hand-back.

Each test is a fault seen live on 28 and 29 December 2026.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.roommind.control import direct_valve, mpc_controller
from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.circulation import read_trv_flow
from custom_components.roommind.hybrid_master.persistence import heat_loss_from_dict

T0 = datetime(2026, 12, 29, 0, 0)
MASTER = "climate.master_thermostat"
KITCHEN = "climate.kitchen_trv"
HALL = "climate.hall_trv"
BED = "climate.bedroom_trv"
OPEN = "number.kitchen_opening"
CLOSE = "number.kitchen_closing"
VALVE = {"valve_opening_entity": OPEN, "valve_closing_entity": CLOSE}


class House:
    """States that follow the service calls, and a manager on top of them."""

    def __init__(self, **cfg) -> None:
        self.states: dict[str, SimpleNamespace] = {}
        self.climate(MASTER, 19.0, 18.5, "heating")
        for eid in (KITCHEN, HALL, BED):
            self.climate(eid, 4.0, 20.0, "idle")
        self.number(OPEN, 100)
        self.number(CLOSE, 100)
        self.calls: list[tuple[str, dict]] = []
        hass = MagicMock()
        hass.states.get = self.states.get
        hass.config.units.temperature_unit = "°C"
        hass.services.async_call = AsyncMock(side_effect=self._call)
        raw = {
            "enabled": True,
            "master_thermostat": MASTER,
            "heat_source_driver": "generic",
            "escalation": {
                "debounce_start_minutes": 5,
                "debounce_stop_minutes": 5,
                "presence_home_delay_minutes": 0,
                "min_change_minutes": 0,
            },
            "circulation": {"exclude_rooms": ["bedroom"], "min_open": 2},
        }
        raw.update(cfg)
        self.manager = HybridMasterManager(hass, HybridMasterConfig.from_dict(raw))
        self.rooms = {
            "kitchen": {"devices": [{"entity_id": KITCHEN, "type": "trv"}]},
            "hall": {"devices": [{"entity_id": HALL, "type": "trv"}]},
            "bedroom": {"devices": [{"entity_id": BED, "type": "trv"}]},
        }
        self.live = {
            "kitchen": {"commanded_mode": "heating", "heating_power": 100, "heat_target": 21.0, "current_temp": 19.0},
            "hall": {"commanded_mode": "idle", "heating_power": 0, "heat_target": 19.0, "current_temp": 20.0},
            "bedroom": {"commanded_mode": "idle", "heating_power": 0, "heat_target": 17.0, "current_temp": 18.0},
        }

    def climate(self, eid: str, setpoint: float, measured: float, action: str) -> None:
        self.states[eid] = SimpleNamespace(
            state="heat",
            attributes={
                "temperature": setpoint,
                "current_temperature": measured,
                "hvac_action": action,
                "max_temp": 35.0,
            },
        )

    def number(self, eid: str, value: float) -> None:
        self.states[eid] = SimpleNamespace(state=str(value), attributes={"min": 0, "max": 100, "step": 1})

    async def _call(self, domain: str, service: str, data: dict, **_kw) -> None:
        self.calls.append((f"{domain}.{service}", data))
        state = self.states[data["entity_id"]]
        if service == "set_temperature":
            state.attributes["temperature"] = data["temperature"]
        elif service == "set_value":
            state.state = str(data["value"])

    async def run(self, minute: float, **kw):
        return await self.manager.async_evaluate_and_apply(
            now=T0 + timedelta(minutes=minute), rooms=self.rooms, room_states=self.live, **kw
        )

    def sent(self, eid: str) -> list:
        return [d.get("temperature", d.get("value")) for _, d in self.calls if d["entity_id"] == eid]


@pytest.fixture(autouse=True)
def _valves():
    direct_valve.clear_valve_cache()
    yield
    direct_valve.clear_valve_cache()


@pytest.mark.asyncio
async def test_a_held_room_keeps_asking_so_the_master_does_not_flap():
    house = House()
    targets = []
    for minute in range(0, 60):
        decision = await house.run(minute)
        targets.append(decision.master_target)
    assert set(house.manager.circ.held) == {KITCHEN, HALL}
    assert decision.metadata["demanding_rooms"] == ["kitchen"]
    raised = targets[targets.index(19.5) :]
    assert set(raised) == {19.5}  # raised once and kept there, not back and forth
    assert house.sent(MASTER) == [19.5]


@pytest.mark.asyncio
async def test_a_valve_pinned_open_counts_as_open_and_a_nearly_closed_one_does_not():
    house = House()
    house.rooms["kitchen"]["devices"][0].update(VALVE)
    direct_valve._valve_sent[KITCHEN] = direct_valve._Held(direct_valve._now(), 39, 21.0, OPEN, CLOSE)
    house.climate(BED, 21.0, 18.0, "heating")
    for minute in range(0, 10):
        decision = await house.run(minute)
    assert decision.metadata["circulation_radiators_open"] == 2  # idle, but pinned at 39 %
    assert house.manager.circ.held == {}

    heating = house.states[BED]
    assert read_trv_flow(BED, heating).open and not read_trv_flow(BED, heating, pinned=False).open


@pytest.mark.asyncio
async def test_a_held_valve_pinned_nearly_closed_is_opened_too():
    """The setpoint went to 35 while the valve stayed pinned at 5 %."""
    house = House(circulation={"exclude_rooms": ["bedroom", "hall"], "min_open": 1, "open_delay_minutes": 0})
    house.rooms["kitchen"]["devices"][0].update(VALVE)
    house.number(OPEN, 5)
    house.number(CLOSE, 95)
    direct_valve._valve_sent[KITCHEN] = direct_valve._Held(direct_valve._now(), 5, 21.0, OPEN, CLOSE)
    await house.run(0)
    assert house.sent(KITCHEN) == [35.0]
    assert house.sent(OPEN) == [100] and house.sent(CLOSE) == [0]
    await house.run(1)
    assert house.sent(OPEN) == [100]  # once


@pytest.mark.asyncio
async def test_a_valve_at_its_default_gets_no_extra_writes():
    house = House(circulation={"exclude_rooms": ["bedroom", "hall"], "min_open": 1, "open_delay_minutes": 0})
    house.rooms["kitchen"]["devices"][0].update(VALVE)
    await house.run(0)
    assert house.sent(KITCHEN) == [35.0] and house.sent(OPEN) == [] and house.sent(CLOSE) == []


@pytest.mark.asyncio
async def test_a_raise_below_the_measured_temperature_holds_no_valves():
    house = House()
    house.climate(MASTER, 19.0, 20.4, "idle")
    for minute in range(0, 30):
        decision = await house.run(minute)
    assert decision.active and decision.master_target == 19.5
    assert decision.metadata["circulation_heating"] is False and house.manager.circ.held == {}
    # The room cools below the raised target: now heat is on its way
    house.climate(MASTER, 19.5, 19.4, "idle")
    decision = await house.run(31)
    assert decision.metadata["circulation_heating"] is True and house.manager.circ.held


@pytest.mark.asyncio
async def test_radiators_of_rooms_outside_every_group_count_as_open():
    house = House()
    house.climate(BED, 21.0, 18.0, "heating")
    house.climate(HALL, 21.0, 18.0, "heating")
    decision = await house.run(0)
    assert decision.metadata["circulation_radiators_open"] == 2


@pytest.mark.asyncio
async def test_a_device_that_does_not_exist_is_reported_after_the_start(caplog):
    house = House(demand_groups=[{"name": "rooms", "delta": 0.5, "trvs": ["climate.gone_trv", BED]}])
    assert (await house.run(0)).metadata["missing_entities"] == []
    assert (await house.run(9)).metadata["missing_entities"] == []
    await house.run(10)
    decision = await house.run(11)
    assert decision.metadata["missing_entities"] == ["climate.gone_trv"]
    assert caplog.text.count("climate.gone_trv is in the settings but does not exist") == 1
    house.climate("climate.gone_trv", 17.0, 17.0, "idle")
    assert (await house.run(12)).metadata["missing_entities"] == []


@pytest.mark.asyncio
async def test_taking_a_trv_forgets_the_rooms_last_command():
    """Kept, the room control reported its own circulation as an external controller."""
    house = House(circulation={"exclude_rooms": ["bedroom", "hall"], "min_open": 1, "open_delay_minutes": 0})
    mpc_controller._last_commands[KITCHEN] = {"service": "set_temperature", "temperature": 4.0}
    await house.run(0)
    assert KITCHEN in house.manager.circ.held and KITCHEN not in mpc_controller._last_commands


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["control_off", "shutdown", "room_off"])
async def test_a_room_trv_gets_its_setpoint_back_when_no_room_control_takes_it(how):
    house = House(
        circulation={
            "exclude_rooms": ["bedroom", "hall"],
            "min_open": 1,
            "open_delay_minutes": 0,
            "close_delay_minutes": 0,
        }
    )
    await house.run(0)
    assert house.sent(KITCHEN) == [35.0]
    if how == "control_off":
        await house.run(1, climate_control_active=False)
    elif how == "shutdown":
        await house.manager.async_shutdown()
    else:
        house.rooms["kitchen"]["climate_control_enabled"] = False
        house.climate(BED, 21.0, 18.0, "heating")
        await house.run(1)
        await house.run(2)
    assert house.sent(KITCHEN) == [35.0, 4.0]


def test_an_impossible_supply_temperature_is_dropped_from_the_history():
    good = {"day": "2026-12-18", "avg_supply": 48.0, "carnot_pct": 47}
    bad = {"day": "2026-12-17", "avg_supply": 138.9, "carnot_pct": 102, "cop": 3.4}
    state = heat_loss_from_dict({"history": [bad, good]})
    assert state.history == [{**bad, "avg_supply": None, "carnot_pct": None}, good]
