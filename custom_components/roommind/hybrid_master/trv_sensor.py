"""Which temperature a TRV regulates on: its own sensor or one in the room (fork extension).

A TRV measures next to the radiator and closes long before the room is warm. TRVs with an
external temperature input (SONOFF TRVZB through Zigbee2MQTT: a number
``…external_temperature_input`` and a select ``…temperature_sensor_select``) can regulate on a
temperature sent to them instead. Per TRV (``trv_sensors`` in the settings):

- not listed: the TRV keeps its own sensor, nothing is written (the default);
- ``room``: the temperature sensor of its RoomMind room; for a master-zone TRV what the master
  thermostat measures;
- an entity id: that sensor.

The TRV does not fall back by itself: it kept a value for as long as nothing new came. So:
- a value goes out when it moved ``WRITE_STEP`` or ``REFRESH`` has passed;
- without a usable reading for ``GIVE_UP`` the TRV goes back to its own sensor, and to the room
  sensor again once there is one;
- it also goes back when Hybrid Master, live mode or RoomMind's control of the room is switched
  off, on unload and when Home Assistant stops. Only a crash or power cut of Home Assistant
  leaves a TRV on its last value;
- which TRVs were switched is stored, so one whose choice was removed is still handed back after
  a restart.

Never a TRV on its own measurement: a source on the same device, or on another TRV that is
itself fed, is refused.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import async_device_call
from ..utils.device_utils import get_trv_eids
from ..utils.temp_utils import celsius_to_ha_temp, ha_temp_to_celsius
from .models import SENSOR_ROOM, HybridMasterConfig, parse_float

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
WRITE_STEP = 0.2  # K
REFRESH = 15 * 60.0
GIVE_UP = 30 * 60.0
# A sensor that reported nothing for this long is dead, whatever value it still shows. Battery
# sensors repeat an unchanged value about once an hour.
STALE_REPORT = 3 * 3600.0
# Wait before a failed or unconfirmed command goes out again.
RETRY = 5 * 60.0
PLAUSIBLE = (5.0, 40.0)

NUMBER_KEY = "external_temperature_input"
SELECT_KEY = "temperature_sensor_select"
# Option names differ per Zigbee2MQTT version.
OWN_OPTIONS = ("local_temperature", "internal", "local")
EXTERNAL_OPTIONS = ("remote_temperature", "external", "external_temperature")

_UNUSABLE = {"unavailable", "unknown", "none", ""}


@dataclass
class TrvInput:
    """The two entities of a TRV's external temperature input."""

    number: str
    select: str


@dataclass
class _Fed:
    """A TRV this layer switched to an external temperature."""

    good_at: float  # last usable reading
    sent: float | None = None
    sent_at: float | None = None
    failed_at: float | None = None
    select_at: float | None = None


def _usable(state: Any) -> bool:
    return state is not None and str(state.state).lower() not in _UNUSABLE


class TrvSensorFeeder:
    """Sends room temperatures to the TRVs that should regulate on them."""

    def __init__(self, hass: Any, store: Any | None = None) -> None:
        self.hass = hass
        self._store = store
        self._loaded = False
        self._stopped = False
        self._fed: dict[str, _Fed] = {}
        # Per configured TRV, for the settings page: state, source and the value sent.
        self.status: dict[str, dict[str, Any]] = {}

    # ---- cycle -------------------------------------------------------------------------------

    async def async_run(
        self, config: HybridMasterConfig, rooms: dict[str, dict[str, Any]], *, active: bool, now: float | None = None
    ) -> None:
        """One cycle; ``active``: Hybrid Master is on and live, and RoomMind controls the climate."""
        now = time.monotonic() if now is None else now
        await self._async_load(now)
        if self._stopped:
            return
        wanted = {c.entity_id: c.sensor for c in config.trv_sensors}
        status: dict[str, dict[str, Any]] = {}
        for eid, sensor in wanted.items():
            status[eid] = await self._async_process(eid, sensor, config, rooms, active, now)
        self.status = status
        for eid in [e for e in self._fed if e not in wanted]:
            await self._async_give_back(eid, now)

    async def _async_process(
        self,
        eid: str,
        sensor: str,
        config: HybridMasterConfig,
        rooms: dict[str, dict[str, Any]],
        active: bool,
        now: float,
    ) -> dict[str, Any]:
        """Feed one TRV or hand it back; returns its status."""
        entities = self._input(eid)
        if entities is None:
            # Also while the registry does not know the TRV any more: nothing to hand back to
            return {"state": "unsupported"}
        source, problem = self._source(eid, sensor, config, rooms)
        if not active:
            problem = "off"
        if problem is not None or source is None:
            await self._async_give_back(eid, now)
            return {"state": problem or "no_source", "source": source}

        value = self._reading(source)
        fed = self._fed.get(eid)
        if value is None:
            if fed is None and self._is_external(entities):
                fed = await self._async_remember(eid, now)  # left on the external input by a crash
            if fed is not None and now - fed.good_at < GIVE_UP:
                return {"state": "waiting", "source": source, "value": fed.sent}
            if fed is not None:
                await self._async_give_back(eid, now)
            return {"state": "no_reading", "source": source}

        if not _usable(self.hass.states.get(entities.number)) or not _usable(self.hass.states.get(entities.select)):
            return {"state": "unavailable", "source": source}
        if fed is None:
            fed = await self._async_remember(eid, now)
        fed.good_at = now
        await self._async_feed(eid, fed, entities, value, now)
        return {
            "state": "active" if self._is_external(entities) else "switching",
            "source": source,
            "value": fed.sent,
        }

    async def _async_feed(self, eid: str, fed: _Fed, entities: TrvInput, value: float, now: float) -> None:
        if fed.failed_at is not None and now - fed.failed_at < RETRY:
            return
        due = fed.sent is None or fed.sent_at is None or abs(value - fed.sent) >= WRITE_STEP - 1e-6
        if due or now - (fed.sent_at or 0.0) >= REFRESH:
            data = {"entity_id": entities.number, "value": round(celsius_to_ha_temp(self.hass, value), 1)}
            if not await self._async_call("number", "set_value", data):
                fed.failed_at = now
                return
            fed.sent, fed.sent_at = value, now
        fed.failed_at = None
        # Only after a value went out: the TRV would regulate on whatever it was sent last.
        if not self._is_external(entities) and (fed.select_at is None or now - fed.select_at >= RETRY):
            fed.select_at = now
            _LOGGER.info("Hybrid Master: %s regulates on an external temperature from now on", eid)
            await self._async_select(entities, EXTERNAL_OPTIONS)

    async def _async_give_back(self, eid: str, now: float) -> None:
        """Back to the TRV's own sensor; remembered until the TRV shows it."""
        fed = self._fed.get(eid)
        if fed is None:
            return
        entities = self._input(eid)
        state = self.hass.states.get(entities.select) if entities else None
        # Just switched to external, the state may still show the own sensor: send it back anyway
        in_flight = fed.select_at is not None and now - fed.select_at < RETRY
        if entities is None or state is None or (state.state in OWN_OPTIONS and not in_flight):
            del self._fed[eid]
            await self._async_save()
            return
        if not _usable(state) or (fed.failed_at is not None and now - fed.failed_at < RETRY):
            return
        fed.failed_at = now
        fed.sent = fed.sent_at = fed.select_at = None
        _LOGGER.info("Hybrid Master: %s back to its own temperature sensor", eid)
        await self._async_select(entities, OWN_OPTIONS)

    async def async_stop(self) -> None:
        """Home Assistant stops or the integration unloads: every TRV back to its own sensor.

        They stay on record: a command that did not arrive is repeated after the next start.
        """
        self._stopped = True
        inputs = [entities for eid in self._fed if (entities := self._input(eid)) is not None]
        await asyncio.gather(*(self._async_select(entities, OWN_OPTIONS) for entities in inputs))

    # ---- where the temperature comes from ----------------------------------------------------

    def _source(
        self, eid: str, sensor: str, config: HybridMasterConfig, rooms: dict[str, dict[str, Any]]
    ) -> tuple[str | None, str | None]:
        """(source entity, why it cannot be used)."""
        own_rooms = [r for r in rooms.values() if eid in get_trv_eids(r.get("devices") or [])]
        if any(not r.get("climate_control_enabled", True) for r in own_rooms):
            return None, "off"
        source: str | None = sensor
        if sensor == SENSOR_ROOM:
            if eid in config.master_zone_trvs:
                source = config.master_thermostat
            else:
                # Shared by several rooms there is no single room temperature
                source = (own_rooms[0].get("temperature_sensor") or None) if len(own_rooms) == 1 else None
        if not source:
            return None, "no_source"
        registry = er.async_get(self.hass)

        def device(entity_id: str) -> str | None:
            entry = registry.async_get(entity_id)
            return entry.device_id if entry is not None else None

        fed_trvs = {eid, *(c.entity_id for c in config.trv_sensors)}
        source_device = device(source)
        if source in fed_trvs or (source_device is not None and source_device in {device(t) for t in fed_trvs}):
            return source, "own_sensor"
        return source, None

    def _reading(self, entity_id: str) -> float | None:
        """The source's temperature in °C, None when missing, dead or implausible."""
        state = self.hass.states.get(entity_id)
        if not _usable(state):
            return None
        raw = state.attributes.get("current_temperature") if entity_id.startswith("climate.") else state.state
        value = parse_float(raw)
        if value is None or (dt_util.utcnow() - state.last_reported).total_seconds() > STALE_REPORT:
            return None
        celsius = round(ha_temp_to_celsius(self.hass, value, entity_id=entity_id), 1)
        return celsius if PLAUSIBLE[0] <= celsius <= PLAUSIBLE[1] else None

    # ---- the TRV's entities ------------------------------------------------------------------

    def _input(self, eid: str) -> TrvInput | None:
        """The external temperature input on the TRV's own device, None when it has none."""
        registry = er.async_get(self.hass)
        entry = registry.async_get(eid)
        if entry is None or entry.device_id is None:
            return None
        found: dict[str, str] = {}
        for other in er.async_entries_for_device(registry, entry.device_id):
            for domain, key in (("number", NUMBER_KEY), ("select", SELECT_KEY)):
                if other.domain == domain and (key in str(other.unique_id) or key in other.entity_id):
                    found[domain] = other.entity_id
        return TrvInput(found["number"], found["select"]) if len(found) == 2 else None

    def _is_external(self, entities: TrvInput) -> bool:
        state = self.hass.states.get(entities.select)
        return state is not None and state.state in EXTERNAL_OPTIONS

    async def _async_select(self, entities: TrvInput, wanted: tuple[str, ...]) -> bool:
        state = self.hass.states.get(entities.select)
        options = (state.attributes.get("options") if state is not None else None) or []
        option = next((o for o in wanted if o in options), None)
        if option is None:
            _LOGGER.warning("Hybrid Master: %s has none of the options %s", entities.select, ", ".join(wanted))
            return False
        return await self._async_call("select", "select_option", {"entity_id": entities.select, "option": option})

    async def _async_call(self, domain: str, service: str, data: dict[str, Any]) -> bool:
        try:
            await async_device_call(self.hass, domain, service, data)
        except Exception as err:  # noqa: BLE001 - one TRV must not stop the others
            _LOGGER.warning("Hybrid Master: %s.%s on %s failed: %s", domain, service, data["entity_id"], err)
            return False
        return True

    # ---- which TRVs were switched, across restarts -------------------------------------------

    async def _async_load(self, now: float) -> None:
        if self._loaded:
            return
        self._loaded = True
        raw = await self._store.async_load() if self._store is not None else None
        stored = raw.get("external") if isinstance(raw, dict) else None
        for eid in stored if isinstance(stored, list) else []:
            if isinstance(eid, str):
                self._fed.setdefault(eid, _Fed(good_at=now))

    async def _async_remember(self, eid: str, now: float) -> _Fed:
        """Stored before the TRV is switched, so a crash in between loses nothing."""
        fed = self._fed[eid] = _Fed(good_at=now)
        await self._async_save()
        return fed

    async def _async_save(self) -> None:
        if self._store is not None:
            await self._store.async_save({"external": sorted(self._fed)})
