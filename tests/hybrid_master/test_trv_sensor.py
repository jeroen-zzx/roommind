"""TRVs that regulate on a room sensor (hybrid_master/trv_sensor.py), against a real Home Assistant core."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_test_home_assistant

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.schema import (
    HybridMasterSettingsError,
    normalize_hybrid_master_settings,
)
from custom_components.roommind.hybrid_master.trv_sensor import GIVE_UP, REFRESH, RETRY, TrvSensorFeeder

MASTER = "climate.master_thermostat"
SENSOR = "sensor.bedroom_temp"
OPTIONS = ["local_temperature", "remote_temperature", "remote_source_offline"]


class House:
    """A real hass with TRVs whose number and select entities follow the service calls."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.calls: list[tuple[str, object]] = []
        self.deliver = True
        self.fail = False
        self.entry = MockConfigEntry(domain="mqtt")
        self.entry.add_to_hass(hass)
        hass.services.async_register("number", "set_value", self._number)
        hass.services.async_register("select", "select_option", self._select)

    def _record(self, call: ServiceCall, key: str) -> None:
        if self.fail:
            raise RuntimeError("no answer")
        eid = call.data["entity_id"]
        self.calls.append((eid, call.data[key]))
        if self.deliver:
            state = self.hass.states.get(eid)
            self.hass.states.async_set(eid, str(call.data[key]), dict(state.attributes) if state else {})

    async def _number(self, call: ServiceCall) -> None:
        self._record(call, "value")

    async def _select(self, call: ServiceCall) -> None:
        self._record(call, "option")

    def add_trv(self, name: str, *, external: bool = True) -> str:
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.entry.entry_id, identifiers={("mqtt", name)}
        )
        registry = er.async_get(self.hass)
        entities = [("climate", "climate", name)]
        if external:
            entities += [
                ("number", "external_temperature_input", f"{name}_external_temperature_input"),
                ("select", "temperature_sensor_select", f"{name}_temperature_sensor_select"),
            ]
        for domain, key, object_id in entities:
            registry.async_get_or_create(
                domain,
                "mqtt",
                f"{name}_{key}_zigbee2mqtt",
                suggested_object_id=object_id,
                device_id=device.id,
                config_entry=self.entry,
            )
        self.hass.states.async_set(f"climate.{name}", "heat", {"current_temperature": 23.0, "temperature": 21.0})
        if external:
            self.hass.states.async_set(f"number.{name}_external_temperature_input", "0")
            self.hass.states.async_set(
                f"select.{name}_temperature_sensor_select", "local_temperature", {"options": OPTIONS}
            )
        return f"climate.{name}"

    def select(self, name: str) -> str:
        return self.hass.states.get(f"select.{name}_temperature_sensor_select").state

    def take(self) -> list[tuple[str, object]]:
        calls, self.calls = self.calls, []
        return calls


@pytest_asyncio.fixture
async def house(tmp_path):
    async with async_test_home_assistant(config_dir=str(tmp_path)) as hass:
        yield House(hass)
        await hass.async_stop(force=True)


def _cfg(**kw) -> HybridMasterConfig:
    raw = {
        "enabled": True,
        "master_thermostat": MASTER,
        "trv_sensors": [{"entity_id": "climate.bed", "sensor": "room"}],
    }
    raw.update(kw)
    return HybridMasterConfig.from_dict(raw)


def _rooms(sensor: str = SENSOR, **kw) -> dict:
    return {"bedroom": {"temperature_sensor": sensor, "devices": [{"entity_id": "climate.bed", "type": "trv"}], **kw}}


FED = [("number.bed_external_temperature_input", 19.0), ("select.bed_temperature_sensor_select", "remote_temperature")]
BACK = [("select.bed_temperature_sensor_select", "local_temperature")]


@pytest.mark.asyncio
async def test_value_first_then_the_switch_and_writes_only_on_a_step_or_the_refresh(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert house.take() == FED
    assert feeder.status["climate.bed"] == {"state": "active", "source": SENSOR, "value": 19.0}

    house.hass.states.async_set(SENSOR, "19.1")
    await feeder.async_run(_cfg(), _rooms(), active=True, now=30)
    assert house.take() == []
    house.hass.states.async_set(SENSOR, "19.2")
    await feeder.async_run(_cfg(), _rooms(), active=True, now=60)
    assert house.take() == [("number.bed_external_temperature_input", 19.2)]
    await feeder.async_run(_cfg(), _rooms(), active=True, now=60 + REFRESH)
    assert house.take() == [("number.bed_external_temperature_input", 19.2)]


@pytest.mark.asyncio
async def test_not_chosen_nothing_is_written(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    house.hass.states.async_set("select.bed_temperature_sensor_select", "remote_temperature", {"options": OPTIONS})
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(trv_sensors=[]), _rooms(), active=True, now=0)
    assert house.take() == [] and feeder.status == {}


@pytest.mark.asyncio
async def test_no_reading_goes_back_after_half_an_hour_and_returns_with_the_sensor(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    house.take()
    house.hass.states.async_set(SENSOR, "unavailable")
    await feeder.async_run(_cfg(), _rooms(), active=True, now=GIVE_UP - 1)
    assert house.take() == [] and feeder.status["climate.bed"]["state"] == "waiting"
    await feeder.async_run(_cfg(), _rooms(), active=True, now=GIVE_UP + 1)
    assert house.take() == BACK and feeder.status["climate.bed"]["state"] == "no_reading"
    await feeder.async_run(_cfg(), _rooms(), active=True, now=GIVE_UP + 31)
    assert house.take() == []
    house.hass.states.async_set(SENSOR, "19.0")
    await feeder.async_run(_cfg(), _rooms(), active=True, now=GIVE_UP + 61)
    assert house.take() == FED


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["138.9", "-3", "nan", "unknown"])
async def test_an_implausible_reading_is_never_sent(house, bad):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, bad)
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert house.take() == [] and feeder.status["climate.bed"]["state"] == "no_reading"


@pytest.mark.asyncio
async def test_a_sensor_that_stopped_reporting_counts_as_no_reading(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    feeder = TrvSensorFeeder(house.hass)
    later = dt_util.utcnow() + timedelta(hours=3, minutes=1)
    with patch("custom_components.roommind.hybrid_master.trv_sensor.dt_util.utcnow", return_value=later):
        await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert house.take() == [] and feeder.status["climate.bed"]["state"] == "no_reading"


@pytest.mark.asyncio
async def test_master_zone_trv_gets_what_the_master_measures(house):
    house.add_trv("bed")
    house.hass.states.async_set(MASTER, "heat", {"current_temperature": 20.4})
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(master_zone_trvs=["climate.bed"]), {}, active=True, now=0)
    assert house.take()[0] == ("number.bed_external_temperature_input", 20.4)


@pytest.mark.asyncio
async def test_never_its_own_measurement(house):
    """The TRV itself, a sensor on its device, or another TRV that is fed as well."""
    house.add_trv("bed")
    house.add_trv("kids")
    device = er.async_get(house.hass).async_get("climate.bed").device_id
    own = er.async_get(house.hass).async_get_or_create(
        "sensor", "mqtt", "bed_local_temperature", suggested_object_id="bed_local", device_id=device
    )
    house.hass.states.async_set(own.entity_id, "23.0")
    feeder = TrvSensorFeeder(house.hass)
    for source in ("climate.bed", own.entity_id):
        await feeder.async_run(_cfg(), _rooms(source), active=True, now=0)
        assert feeder.status["climate.bed"]["state"] == "own_sensor"
    pair = [
        {"entity_id": "climate.bed", "sensor": "climate.kids"},
        {"entity_id": "climate.kids", "sensor": "climate.bed"},
    ]
    await feeder.async_run(_cfg(trv_sensors=pair), _rooms(), active=True, now=0)
    assert {s["state"] for s in feeder.status.values()} == {"own_sensor"}
    # A TRV on its own sensor may serve another one
    one = [{"entity_id": "climate.bed", "sensor": "climate.kids"}]
    await feeder.async_run(_cfg(trv_sensors=one), _rooms(), active=True, now=0)
    assert house.take()[0] == ("number.bed_external_temperature_input", 23.0)


@pytest.mark.asyncio
async def test_no_source_or_no_input_leaves_the_trv_alone(house):
    house.add_trv("bed", external=False)
    house.hass.states.async_set(SENSOR, "19.0")
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert feeder.status["climate.bed"]["state"] == "unsupported"
    house.add_trv("bed")
    await feeder.async_run(_cfg(), _rooms(""), active=True, now=0)
    assert feeder.status["climate.bed"]["state"] == "no_source"
    # Shared by two rooms: there is no single room temperature
    shared = {"a": _rooms()["bedroom"], "b": _rooms()["bedroom"]}
    await feeder.async_run(_cfg(), shared, active=True, now=0)
    assert feeder.status["climate.bed"]["state"] == "no_source" and house.take() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["inactive", "room_off", "removed"])
async def test_goes_back_when_switched_off_and_is_repeated_until_the_trv_shows_it(house, how):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    house.take()

    async def run(now: float) -> None:
        await feeder.async_run(
            _cfg(trv_sensors=[]) if how == "removed" else _cfg(),
            _rooms(climate_control_enabled=how != "room_off"),
            active=how != "inactive",
            now=now,
        )

    house.deliver = False  # Zigbee2MQTT took the command, the TRV did not
    await run(1000)
    assert house.take() == BACK
    await run(1030)
    assert house.take() == []
    house.deliver = True
    await run(1000 + RETRY)
    assert house.take() == BACK and house.select("bed") == "local_temperature"
    await run(3000)
    assert house.take() == [] and feeder._fed == {}


@pytest.mark.asyncio
async def test_switched_back_while_the_switch_was_still_on_its_way(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    house.deliver = False
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert house.take() == FED and house.select("bed") == "local_temperature"
    await feeder.async_run(_cfg(trv_sensors=[]), _rooms(), active=True, now=30)
    assert house.take() == BACK


@pytest.mark.asyncio
async def test_a_failed_value_never_switches_the_trv(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    house.fail = True
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    house.fail = False
    await feeder.async_run(_cfg(), _rooms(), active=True, now=30)
    assert house.take() == [] and house.select("bed") == "local_temperature"
    await feeder.async_run(_cfg(), _rooms(), active=True, now=RETRY)
    assert house.take() == FED


@pytest.mark.asyncio
async def test_a_removed_choice_is_still_handed_back_after_a_restart(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    store = SimpleNamespace(async_load=AsyncMock(return_value=None), async_save=AsyncMock())
    await TrvSensorFeeder(house.hass, store).async_run(_cfg(), _rooms(), active=True, now=0)
    store.async_save.assert_awaited_with({"external": ["climate.bed"]})
    house.take()
    store.async_load.return_value = {"external": ["climate.bed", 5]}
    again = TrvSensorFeeder(house.hass, store)
    await again.async_run(_cfg(trv_sensors=[]), _rooms(), active=True, now=0)
    assert house.take() == BACK
    await again.async_run(_cfg(trv_sensors=[]), _rooms(), active=True, now=30)
    store.async_save.assert_awaited_with({"external": []})


@pytest.mark.asyncio
async def test_external_left_by_a_crash_goes_back_without_a_reading(house):
    house.add_trv("bed")
    house.hass.states.async_set("select.bed_temperature_sensor_select", "remote_temperature", {"options": OPTIONS})
    feeder = TrvSensorFeeder(house.hass)
    await feeder.async_run(_cfg(), _rooms(), active=True, now=0)
    assert house.take() == []
    await feeder.async_run(_cfg(), _rooms(), active=True, now=GIVE_UP + 1)
    assert house.take() == BACK


@pytest.mark.asyncio
async def test_manager_feeds_live_only_and_hands_back_when_home_assistant_stops(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    house.hass.states.async_set(MASTER, "heat", {"temperature": 20.0, "current_temperature": 20.0})
    settings = {
        "enabled": True,
        "dry_run": True,
        "system_mode": "boiler_only",
        "master_thermostat": MASTER,
        "trv_sensors": [{"entity_id": "climate.bed", "sensor": "room"}],
    }
    manager = HybridMasterManager(house.hass)
    await manager.async_prepare(settings)
    decision = await manager.async_run_cycle(settings, rooms=_rooms(), room_states={})
    assert house.take() == [] and decision.metadata["trv_sensors"]["climate.bed"]["state"] == "off"
    live = {**settings, "dry_run": False}
    decision = await manager.async_run_cycle(live, rooms=_rooms(), room_states={})
    assert house.take() == FED and decision.metadata["trv_sensors"]["climate.bed"]["state"] == "active"
    # Shutdown jobs run before Home Assistant stops its integrations
    await house.hass.async_stop(force=True)
    assert house.take() == BACK
    await manager.async_run_cycle(live, rooms=_rooms(), room_states={})
    assert house.take() == []


@pytest.mark.asyncio
async def test_unload_hands_back(house):
    house.add_trv("bed")
    house.hass.states.async_set(SENSOR, "19.0")
    settings = {"enabled": True, "system_mode": "boiler_only", "master_thermostat": MASTER}
    settings["trv_sensors"] = [{"entity_id": "climate.bed", "sensor": "room"}]
    manager = HybridMasterManager(house.hass)
    await manager.async_prepare(settings)
    await manager.async_run_cycle(settings, rooms=_rooms(), room_states={})
    house.take()
    await manager.async_shutdown()
    assert house.take() == BACK and house.hass._shutdown_jobs == []


def test_settings_are_checked():
    ok = [{"entity_id": "climate.bed", "sensor": "room"}, {"entity_id": "climate.kids", "sensor": SENSOR}]
    assert normalize_hybrid_master_settings({"trv_sensors": ok})["trv_sensors"] == ok
    assert normalize_hybrid_master_settings({})["trv_sensors"] == []
    for bad in (
        [ok[0], ok[0]],
        [{"entity_id": "sensor.x", "sensor": "room"}],
        [{"entity_id": "climate.bed", "sensor": "light.x"}],
        [{"entity_id": "climate.bed", "sensor": "climate.bed"}],
        [{"entity_id": "climate.bed", "sensor": "climate.roommind_bed"}],
        [{"entity_id": "climate.bed"}],
    ):
        with pytest.raises(HybridMasterSettingsError):
            normalize_hybrid_master_settings({"trv_sensors": bad})
