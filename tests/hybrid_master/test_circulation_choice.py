"""Which radiators the circulation opens: chosen by Hybrid Master, not by a list (v2.3.0-hybrid.4)."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.circulation import (
    CirculationState,
    TrvFlow,
    circulation_trvs,
    evaluate_circulation,
)
from custom_components.roommind.hybrid_master.models import CirculationConfig

T0 = datetime(2026, 12, 31, 12, 0)
MASTER = "climate.master"
NOW = CirculationConfig(open_delay_minutes=0, close_delay_minutes=0, min_open=1)


def _room(*trvs: str, **kw) -> dict:
    return {"devices": [{"entity_id": t, "type": "trv"} for t in trvs], **kw}


def _flow(eid: str, *, open_: bool = False, sp: float = 17.0) -> TrvFlow:
    return TrvFlow(entity_id=eid, available=True, open=open_, setpoint=sp, hvac_mode="heat")


def _first(deficits: dict[str, float], output_w: dict[str, float] | None = None, trvs: str = "abc") -> str:
    action = evaluate_circulation(
        CirculationState(), NOW, T0, [_flow(t) for t in trvs], [], deficits=deficits, output_w=output_w
    )
    return action.opens[0][0]


# --- which ones take part ---------------------------------------------------------------------


def test_every_heated_room_takes_part_except_the_excluded_ones():
    rooms = {
        "bath": _room("climate.b1", "climate.b2"),
        "bed": _room("climate.bed"),
        "hall": _room("climate.hall"),
        "garden": _room("climate.garden", is_outdoor=True),
        "office": _room("climate.office", climate_control_enabled=False),
        "server": _room("climate.server", climate_mode="cool_only"),
        "landing": {"devices": [{"entity_id": "climate.airco", "type": "ac"}]},
        "living": _room("climate.zone", "climate.extra"),
    }
    assert circulation_trvs(rooms, ["bed"], ["climate.zone"]) == [
        "climate.b1",
        "climate.b2",
        "climate.hall",
        "climate.extra",
    ]


def test_a_shared_radiator_is_out_when_one_of_its_rooms_is():
    rooms = {"a": _room("climate.shared", "climate.a"), "b": _room("climate.shared")}
    assert circulation_trvs(rooms, ["b"], []) == ["climate.a"]


# --- who goes first ---------------------------------------------------------------------------


def test_the_room_that_needs_heat_most_goes_first_and_else_the_least_warm_one():
    assert _first({"a": 0.5, "b": 2.0, "c": -1.0}) == "b"
    assert _first({"a": -2.0, "b": -0.5, "c": -1.0}) == "b"


def test_about_equal_rooms_are_decided_by_the_largest_radiator():
    watts = {"a": 800.0, "b": 2160.0, "c": 5000.0}
    assert _first({"a": 1.0, "b": 0.8, "c": 0.0}, watts) == "b"
    assert _first({"a": 1.0, "b": 0.7, "c": 0.0}, watts) == "a", "0.3 apart is not equal"
    assert _first({"a": 1.0, "b": 0.8, "c": 0.6}, watts) == "b", "small steps do not add up to equal"
    assert _first({"a": 0.9, "b": 1.0, "c": 0.0}) == "b", "no sizes entered: the coldest"


def test_a_room_without_a_known_target_comes_last():
    assert _first({"b": -3.0}) == "b"


# --- the manager ------------------------------------------------------------------------------


class House:
    def __init__(self, **circulation) -> None:
        self.states = {MASTER: self._climate(21.0, 20.0, "heating")}
        self.rooms = {a: _room(f"climate.{a}") for a in ("bath", "bed", "hall", "toilet")}
        self.live = {a: {"heat_target": 20.0, "current_temp": 21.0} for a in self.rooms}
        for a in self.rooms:
            self.states[f"climate.{a}"] = self._climate(4.0, 21.0, "idle")
        self.calls: list[tuple[str, float]] = []
        hass = SimpleNamespace(
            states=SimpleNamespace(get=self.states.get),
            services=SimpleNamespace(async_call=AsyncMock(side_effect=self._call)),
        )
        self.raw = {
            "enabled": True,
            "master_thermostat": MASTER,
            "heat_source_driver": "generic",
            "circulation": {"min_open": 1, "open_delay_minutes": 5, **circulation},
        }
        self.manager = HybridMasterManager(hass, HybridMasterConfig.from_dict(self.raw))

    @staticmethod
    def _climate(setpoint: float, measured: float, action: str) -> SimpleNamespace:
        attrs = {"temperature": setpoint, "current_temperature": measured, "hvac_action": action, "max_temp": 35.0}
        return SimpleNamespace(state="heat", attributes=attrs)

    async def _call(self, _domain, service, data, **_kw) -> None:
        if service == "set_temperature":
            self.states[data["entity_id"]].attributes["temperature"] = data["temperature"]
            self.calls.append((data["entity_id"], data["temperature"]))

    async def run(self, minute: float):
        return await self.manager.async_evaluate_and_apply(
            now=T0 + timedelta(minutes=minute), rooms=self.rooms, room_states=self.live
        )

    @property
    def held(self) -> set[str]:
        return set(self.manager.circ.held)


@pytest.mark.asyncio
async def test_it_picks_by_itself_skips_an_open_window_and_moves_on_when_one_opens():
    house = House()
    house.live["bed"].update(current_temp=15.0, window_open=True)  # coldest, but airing
    house.live["hall"]["current_temp"] = 20.5
    decision = await house.run(0)
    assert house.held == {"climate.hall"}
    assert decision.metadata["circulation_airing"] == ["climate.bed"]
    house.live["hall"]["window_open"] = True
    house.live["toilet"]["current_temp"] = 20.2
    await house.run(1)
    assert house.held == {"climate.toilet"}


@pytest.mark.asyncio
async def test_an_old_list_is_ignored_and_no_rooms_left_means_no_steering():
    assert (await House(trvs=["climate.gone"]).run(0)).metadata["circulation_entities"] == ["climate.bath"]
    decision = await House(exclude_rooms=["bath", "bed", "hall", "toilet"]).run(0)
    assert decision.reason == "circulation_required"


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["excluded", "control_off", "left_room", "own_room"])
async def test_a_held_radiator_that_may_no_longer_be_used_is_handed_back_and_replaced(how):
    house = House()
    house.live["hall"]["current_temp"] = 20.0
    await house.run(0)
    assert house.held == {"climate.hall"}
    if how == "excluded":
        house.raw["circulation"]["exclude_rooms"] = ["hall"]
    elif how == "own_room":
        house.raw["basis_room"] = "hall"
    elif how == "control_off":
        house.rooms["hall"]["climate_control_enabled"] = False
    else:
        house.rooms["hall"]["devices"] = []
    house.manager.update_config(HybridMasterConfig.from_dict(house.raw))
    await house.run(1)
    assert len(house.held) == 1 and house.held != {"climate.hall"}
    # A room RoomMind controls takes its radiator back itself; else the old setpoint is restored
    restored = ("climate.hall", 4.0) in house.calls
    assert restored is (how in ("control_off", "left_room"))


@pytest.mark.asyncio
async def test_a_setpoint_someone_changed_is_kept_when_the_radiator_drops_out():
    house = House()
    house.live["hall"]["current_temp"] = 20.0
    await house.run(0)
    house.states["climate.hall"].attributes["temperature"] = 19.0
    house.rooms["hall"]["devices"] = []
    await house.run(1)
    assert "climate.hall" not in house.held and house.calls.count(("climate.hall", 4.0)) == 0


@pytest.mark.asyncio
async def test_after_a_restart_it_waits_for_the_room_temperatures():
    house = House()
    known, house.live = house.live, {}
    await house.run(0)
    assert house.held == set()
    known["toilet"]["current_temp"] = 19.0
    house.live = known
    await house.run(0.5)
    assert house.held == {"climate.toilet"}


def _silent(house: House, *rooms: str) -> dict[str, SimpleNamespace]:
    """These radiators have not reported since the start; returns what they will show."""
    later = {f"climate.{a}": house.states[f"climate.{a}"] for a in rooms}
    house.states.update({eid: SimpleNamespace(state="unknown", attributes={}) for eid in later})
    return later


@pytest.mark.asyncio
async def test_after_a_restart_it_waits_until_every_radiator_has_reported():
    """Seen live, 1 January 2027: the one radiator that had reported was opened in a warm room."""
    house = House()
    house.live["hall"]["current_temp"] = 19.0
    later = _silent(house, "bath", "bed", "hall")
    decision = await house.run(0)
    assert house.held == set()
    assert decision.metadata["circulation_reason"] == "waiting_for_flow"
    later["climate.bath"].attributes["hvac_action"] = "heating"
    house.states.update(later)
    decision = await house.run(1)
    assert house.held == set() and decision.metadata["circulation_reason"] == "flow_ok"
    later["climate.bath"].attributes["hvac_action"] = "idle"
    await house.run(6)
    await house.run(11)
    assert house.held == {"climate.hall"}


@pytest.mark.asyncio
async def test_a_shortage_saved_before_the_restart_does_not_skip_the_wait():
    house = House()
    _silent(house, "bath")
    house.manager.circulation.shortage_since = T0 - timedelta(hours=1)
    await house.run(0)
    assert house.held == set()


@pytest.mark.asyncio
async def test_a_radiator_that_never_reports_holds_it_up_for_five_minutes_only_once():
    house = House()
    _silent(house, "bath")
    house.live["toilet"]["current_temp"] = 19.0
    await house.run(0)
    await house.run(4.5)
    assert house.held == set()
    await house.run(5)
    assert house.held == {"climate.toilet"}
    _silent(house, "toilet")  # drops out later on: replaced at once, as before
    await house.run(6)
    assert len(house.held) == 1 and house.held != {"climate.toilet"}


@pytest.mark.asyncio
async def test_a_held_radiator_that_has_not_reported_yet_stays_held_over_a_restart():
    house = House()
    house.live["hall"]["current_temp"] = 19.0
    await house.run(0)
    assert house.held == {"climate.hall"}
    held, house.manager = house.manager.circulation, HybridMasterManager(house.manager.hass, house.manager.config)
    house.manager.circulation = held
    later = _silent(house, "hall")
    house.calls.clear()
    await house.run(1)
    assert house.held == {"climate.hall"}
    house.states.update(later)
    await house.run(2)
    assert house.held == {"climate.hall"} and house.calls == []


@pytest.mark.asyncio
async def test_the_radiator_sizes_of_the_settings_decide_between_equal_rooms():
    house = House()
    house.raw["radiators"] = [{"entity_id": "climate.toilet", "type": "22", "length_cm": 100, "height_mm": 600}]
    house.manager.update_config(HybridMasterConfig.from_dict(house.raw))
    await house.run(0)
    assert house.held == {"climate.toilet"}
