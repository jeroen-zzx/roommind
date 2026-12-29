"""TRVs whose valve RoomMind holds itself (direct valve control), seen from the circulation.

With both degree entities of a TRV linked to its room, RoomMind pins the valve at a set opening
(control/direct_valve.py). What the TRV reports then says nothing about its flow: it shows
``hvac_action: idle`` with the valve pinned wide open, and a setpoint at its maximum does not
move a valve pinned at 5 %. So the circulation reads the pinned opening, and opens such a valve
through the same degree entities.
"""

from __future__ import annotations

from typing import Any

from ..control.direct_valve import _shows, async_set_valve, held_opening
from ..control.mpc_controller import _last_commands
from ..utils.device_utils import ValveEntities, get_valve_off_eids

# A valve pinned below this passes too little water to count as an open radiator.
MIN_FLOW_OPENING = 0.2


def pinned_open(entity_id: str) -> bool | None:
    """Whether the valve RoomMind pins lets enough water through; None when it does not pin it."""
    opening = held_opening(entity_id)
    return None if opening is None else opening >= MIN_FLOW_OPENING


def circulation_valves(rooms: dict[str, dict[str, Any]], valves: dict[str, ValveEntities]) -> dict[str, ValveEntities]:
    """The valves the circulation may pin open itself.

    Not a TRV that takes a position only while it is switched off (#537): the circulation
    switches it to heat, its own controller then opens the valve.
    """
    off = {eid for room in rooms.values() for eid in get_valve_off_eids(room.get("devices") or [])}
    return {eid: valve for eid, valve in valves.items() if eid not in off}


async def async_open_valve(hass: Any, entity_id: str, valve: ValveEntities) -> None:
    """Pin the valve of a held circulation TRV fully open, if it is limited now.

    With the degrees at the device default the TRV opens by itself on the maximum setpoint and
    nothing is sent. Called every cycle while the TRV is held: ``async_set_valve`` sends only a
    change, or again what did not arrive.
    """
    if held_opening(entity_id) is None and _shows(hass, valve.opening, 100) is not False:
        return
    await async_set_valve(
        hass,
        entity_id,
        valve.opening,
        valve.closing,
        100,
        area_id="hybrid_master",
        urgent=True,
        idle_opening=valve.idle_opening,
    )


def forget_room_commands(entity_id: str) -> None:
    """Forget the last setpoint RoomMind's room control sent to a TRV the circulation takes over.

    Kept, the room control found the circulation's setpoint where it had sent its own and
    warned about "an external controller" once it got the TRV back.
    """
    _last_commands.pop(entity_id, None)
