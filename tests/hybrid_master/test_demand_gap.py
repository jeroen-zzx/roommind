"""Demand that stops for a moment and is back within the stop delay (seen live, 29 December 2026)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from custom_components.roommind.hybrid_master.escalation import (
    EscalationContext,
    EscalationState,
    evaluate_escalation,
)
from custom_components.roommind.hybrid_master.models import EconomicBoostConfig, EscalationConfig
from custom_components.roommind.hybrid_master.persistence import state_from_dict, state_to_dict

T0 = datetime(2026, 12, 29, 14, 0)
BASIS = 21.0


class Master:
    """The state machine with a master thermostat that takes every target at once."""

    def __init__(self, scheduled: bool = True, **cfg) -> None:
        base = {
            "debounce_start_minutes": 5,
            "debounce_stop_minutes": 5,
            "presence_home_delay_minutes": 0,
            "min_change_minutes": 0,
        }
        self.cfg = EscalationConfig(**{**base, **cfg})
        self.scheduled = scheduled
        self.state = EscalationState()
        self.setpoint = BASIS

    def run(self, minute: float, demand: bool, **kw) -> tuple[str, float]:
        ctx = {
            "now": T0 + timedelta(minutes=minute),
            "system_mode": "hybrid_heat_pump",
            "has_demand": demand,
            "highest_secondary_target": 22.0 if demand else None,
            "current_master_setpoint": self.setpoint,
            "outdoor_temp": 9.0,
            "season": "winter",
            "is_home": True,
            "escalation_cfg": self.cfg,
            "economic_cfg": EconomicBoostConfig(),
            "scheduled_basis": BASIS if self.scheduled else None,
        }
        result = evaluate_escalation(self.state, EscalationContext(**{**ctx, **kw}))
        if result.master_target is not None:
            if self.setpoint != result.master_target:
                self.state.written_targets.append(result.master_target)
            self.setpoint = result.master_target
        return result.reason, self.setpoint

    def raised(self) -> Master:
        self.run(0, True)
        assert self.run(5, True) == ("step_escalation", 21.5)
        return self


@pytest.mark.parametrize("scheduled", [True, False])
@pytest.mark.parametrize("gap", [0.5, 4.5])
def test_the_master_stays_raised_over_a_short_gap(scheduled, gap):
    master = Master(scheduled).raised()
    assert master.run(10, False) == ("stop_delay", 21.5)
    for minute in (10 + gap, 10.5 + gap, 20):
        assert master.run(minute, True) == ("step_escalation", 21.5)
    assert master.state.demand_active_since == T0


def test_a_gap_right_after_a_restart():
    """The first cycle after a restart has no room readings yet, so no demand."""
    master = Master().raised()
    master.state = state_from_dict(state_to_dict(master.state))
    assert master.run(10, False) == ("stop_delay", 21.5)
    master.state = state_from_dict(state_to_dict(master.state))
    assert master.run(10.5, True) == ("step_escalation", 21.5)


def test_demand_back_after_the_stop_delay_waits_for_the_start_delay():
    master = Master().raised()
    master.run(10, False)
    assert master.run(15, False) == ("return_to_basis", BASIS)
    master.run(15.5, False)
    assert master.run(16, True) == ("idle", BASIS)
    assert master.run(20.5, True) == ("idle", BASIS)
    assert master.run(21, True) == ("step_escalation", 21.5)


def test_every_gap_starts_its_own_stop_delay():
    master = Master().raised()
    for minute in (10, 14, 18):
        assert master.run(minute, False)[1] == 21.5
        assert master.run(minute + 1, True)[1] == 21.5
    assert master.run(22, False) == ("stop_delay", 21.5)
    assert master.run(27, False) == ("return_to_basis", BASIS)


def test_without_a_raise_or_a_stop_delay_the_start_delay_begins_again():
    waiting = Master()
    waiting.run(0, True)
    waiting.run(4, False)
    assert waiting.run(4.5, True) == ("idle", BASIS)
    assert waiting.run(9, True) == ("idle", BASIS)
    assert waiting.run(9.5, True) == ("step_escalation", 21.5)

    immediate = Master(debounce_stop_minutes=0).raised()
    assert immediate.run(10, False) == ("return_to_basis", BASIS)
    assert immediate.run(10.5, True)[1] == BASIS


def test_the_larger_step_keeps_counting_over_a_gap():
    master = Master(winter_boost_delay_minutes=90).raised()
    master.run(80, False)
    assert master.run(81, True) == ("step_escalation", 21.5)
    assert master.run(90, True) == ("step_escalation", 22.0)
    master.run(95, False)
    assert master.run(96, True) == ("step_escalation", 22.0)


def test_leaving_home_still_goes_back():
    master = Master(presence_away_delay_minutes=5).raised()
    master.run(10, False, is_home=False)
    assert master.run(15, False, is_home=False) == ("away_reset", BASIS)
    assert master.run(15.5, True, is_home=False)[1] == BASIS


# --- demand of a room at or below the minimum target (18) never raises, so it runs no timer ---


def test_a_cool_room_asking_first_does_not_use_up_the_start_delay():
    master = Master()
    for minute in (0, 5, 60):
        assert master.run(minute, True, highest_secondary_target=17.0) == ("idle", BASIS)
    assert master.run(60.5, True) == ("idle", BASIS)
    assert master.run(65, True) == ("idle", BASIS)
    assert master.run(65.5, True) == ("step_escalation", 21.5)


def test_a_cool_room_still_asking_does_not_skip_the_stop_delay():
    master = Master().raised()
    assert master.run(10, True, highest_secondary_target=18.0) == ("stop_delay", 21.5)
    assert master.run(12, True) == ("step_escalation", 21.5), "back within the delay: it never stopped"
    master.run(20, True, highest_secondary_target=18.0)
    assert master.run(25, True, highest_secondary_target=18.0) == ("return_to_basis", BASIS)


def test_a_cool_room_does_not_count_towards_the_larger_step():
    master = Master(winter_boost_delay_minutes=90)
    master.run(0, True, highest_secondary_target=17.0)
    master.run(100, True)
    assert master.run(105, True) == ("step_escalation", 21.5)
