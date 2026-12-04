"""Escalation state across restarts (hybrid_master/persistence.py)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.circulation import CirculationState
from custom_components.roommind.hybrid_master.escalation import EscalationState
from custom_components.roommind.hybrid_master.persistence import (
    circulation_from_dict,
    circulation_to_dict,
    restore,
    snapshot,
    state_from_dict,
    state_to_dict,
)

# Placeholder entity ids only.
MASTER = "climate.master_thermostat"
ROOM_TRV = "climate.bedroom_trv"
T0 = datetime(2026, 12, 2, 8, 0)


def test_round_trip_keeps_basis_written_targets_and_timestamps():
    state = EscalationState(
        tado_basis=19.0,
        written_targets=[19.5, 20.0],
        escalated=True,
        last_target=20.0,
        last_change_at=T0,
        demand_active_since=T0,
    )
    restored = state_from_dict(state_to_dict(state))
    assert restored == state


@pytest.mark.parametrize("raw", [None, "garbage", {"tado_basis": "x", "written_targets": ["a", 19.5]}])
def test_malformed_snapshot_gives_defaults(raw):
    restored = state_from_dict(raw)
    assert restored.tado_basis is None
    assert restored.written_targets in ([], [19.5])


class _FakeStore:
    def __init__(self, saved: dict | None) -> None:
        self.saved = saved
        self.async_load = AsyncMock(side_effect=lambda: restore(self.saved))

    def schedule_save(self, state: EscalationState, circulation: CirculationState) -> None:
        self.saved = snapshot(state, circulation)


def _hass(master_setpoint: float) -> SimpleNamespace:
    objs = {
        MASTER: SimpleNamespace(state="heat", attributes={"temperature": master_setpoint, "current_temperature": 19.2}),
        ROOM_TRV: SimpleNamespace(state="heat", attributes={"temperature": 20.0, "current_temperature": 18.0}),
    }
    return SimpleNamespace(states=SimpleNamespace(get=objs.get), services=SimpleNamespace(async_call=AsyncMock()))


@pytest.mark.asyncio
async def test_restart_while_raised_keeps_the_real_basis():
    """Before: after a restart the raised 19.5 became the basis and the next step went to 20.0."""
    cfg = HybridMasterConfig.from_dict(
        {
            "enabled": True,
            "master_thermostat": MASTER,
            "demand_groups": [{"name": "rooms", "delta": 0.5, "trvs": [ROOM_TRV]}],
            "escalation": {"debounce_start_minutes": 0, "presence_home_delay_minutes": 0},
        }
    )
    store = _FakeStore(None)
    first = HybridMasterManager(_hass(19.0), cfg, state_store=store)
    assert (await first.async_evaluate_and_apply(now=T0)).master_target == 19.5
    assert store.saved["escalation"]["written_targets"] == [19.5]

    # Home Assistant restarts; the thermostat still shows the raised 19.5.
    second = HybridMasterManager(_hass(19.5), cfg, state_store=store)
    decision = await second.async_evaluate_and_apply(now=T0)
    assert decision.tado_basis == 19.0
    assert decision.master_target == 19.5


def test_circulation_round_trip_and_old_format():
    circ = CirculationState(
        forced_entity="climate.hall_trv",
        restore_setpoint=17.0,
        restore_hvac_mode="heat",
        forced_setpoint=30.0,
        opened_at=T0,
        open_seconds_today=600.0,
        day=T0.date(),
    )
    assert circulation_from_dict(circulation_to_dict(circ)) == circ
    # Earlier format: escalation fields at the top level, no circulation.
    esc, restored = restore({"tado_basis": 19.0})
    assert esc.tado_basis == 19.0 and restored == CirculationState()
