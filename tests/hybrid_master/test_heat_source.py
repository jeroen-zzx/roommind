"""Quatt integration data (hybrid_master/heat_source.py) and its use in the manager."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.roommind.hybrid_master import HybridMasterConfig, HybridMasterManager
from custom_components.roommind.hybrid_master.heat_source import (
    HeatLossState,
    discover_quatt_entities,
    read_heat_source,
    today_w_per_k,
    update_heat_loss,
)

T0 = datetime(2026, 12, 4, 0, 0)
HUB = "abc123"
# Registry entries as the Quatt integration creates them: <hub>:<device>:<key>. Placeholders.
ENTRIES = [
    ("sensor.cic_mode", "quatt", f"{HUB}:cic:qc.supervisoryControlMode"),
    ("sensor.flow_supply", "quatt", f"{HUB}:flowmeter:flowMeter.waterSupplyTemperature"),
    ("sensor.hp1_water_in", "quatt", f"{HUB}:heatpump_1:hp1.temperatureWaterIn"),
    ("sensor.hp1_outside", "quatt", f"{HUB}:heatpump_1:hp1.temperatureOutside"),
    ("sensor.heat_power", "quatt", f"{HUB}:cic:computedHeatPower"),
    ("sensor.boiler_heat", "quatt", f"{HUB}:boiler:boiler.computedBoilerHeatPower"),
    ("sensor.cop_simple", "quatt", f"{HUB}:cic:computedCop"),
    ("sensor.cop_quatt", "quatt", f"{HUB}:cic:computedQuattCop"),
    ("binary_sensor.flame", "quatt", f"{HUB}:boiler:boiler.otFbFlameOn"),
    ("sensor.gas_price", "quatt", f"{HUB}:cic:qc.gasPriceUsed"),
    ("sensor.other", "other", f"{HUB}:cic:computedHeatPower"),
]
STATES = {
    "sensor.cic_mode": "3",
    "sensor.flow_supply": "38.5",
    "sensor.hp1_water_in": "33.0",
    "sensor.hp1_outside": "2.0",
    "sensor.heat_power": "4200",
    "sensor.boiler_heat": "1800",
    "sensor.cop_quatt": "3.1",
    "binary_sensor.flame": "on",
    "sensor.gas_price": "unavailable",
}


def _get(eid: str):
    return SimpleNamespace(state=STATES[eid], attributes={}) if eid in STATES else None


def test_discovery_by_key_with_preference_order():
    found = discover_quatt_entities(ENTRIES)
    assert found["mode"] == "sensor.cic_mode"
    assert found["cop"] == "sensor.cop_quatt"  # preferred over computedCop
    assert found["heat_power"] == "sensor.heat_power"  # not the non-Quatt entity
    assert "flow_rate" not in found


def test_reading_values_mode_and_boiler():
    reading = read_heat_source(_get, discover_quatt_entities(ENTRIES))
    assert reading.mode == 3 and reading.mode_name == "heat_pump_and_boiler"
    assert reading.total_heat_power == 6000
    assert reading.boiler_active is True and reading.boiler_flame is True
    assert reading.gas_price is None
    assert reading.as_dict()["supply_temp"] == 38.5


def test_heat_loss_per_day():
    state = HeatLossState()
    now = T0
    # 24 h at 3000 W with indoor 20, outdoor 0: 3000 W / 20 K = 150 W/K.
    for _ in range(24 * 6):  # 00:00 .. 23:50
        update_heat_loss(state, now, 3000.0, 20.0, 0.0)
        now += timedelta(minutes=10)
    assert today_w_per_k(state) == pytest.approx(150.0)
    update_heat_loss(state, T0 + timedelta(days=1, minutes=5), 3000.0, 20.0, 0.0)
    assert state.yesterday_w_per_k == pytest.approx(150.0)
    assert state.yesterday_heat_kwh == pytest.approx(72.0, rel=0.01)


def test_heat_loss_skips_gaps_and_missing_values():
    state = HeatLossState()
    update_heat_loss(state, T0, 3000.0, 20.0, 0.0)
    update_heat_loss(state, T0 + timedelta(hours=2), 3000.0, 20.0, 0.0)  # gap > 15 min
    update_heat_loss(state, T0 + timedelta(hours=2, minutes=10), None, 20.0, 0.0)
    assert state.heat_wh == 0.0 and today_w_per_k(state) is None


@pytest.mark.asyncio
async def test_manager_uses_quatt_for_outdoor_and_economic_values():
    master = "climate.master_thermostat"
    objs = {eid: _get(eid) for eid in STATES}
    objs[master] = SimpleNamespace(state="heat", attributes={"temperature": 19.0, "current_temperature": 19.2})
    hass = SimpleNamespace(states=SimpleNamespace(get=objs.get), services=SimpleNamespace(async_call=AsyncMock()))
    cfg = HybridMasterConfig.from_dict(
        {
            "enabled": True,
            "dry_run": True,
            "master_thermostat": master,
            "heat_source_driver": "quatt_cic",
            "economic_boost": {"enabled": True},
        }
    )
    manager = HybridMasterManager(hass, cfg)
    manager._quatt_entities = discover_quatt_entities(ENTRIES)
    decision = await manager.async_evaluate_and_apply(now=T0)
    source = decision.metadata["heat_source"]
    assert source["mode_name"] == "heat_pump_and_boiler" and source["total_heat_power"] == 6000
    assert decision.metadata["circulation_missing"] is True  # dry-run still evaluates

    manager.update_config(HybridMasterConfig.from_dict({"enabled": True, "heat_source_driver": "generic"}))
    assert manager.quatt_entities() == {}
