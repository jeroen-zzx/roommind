"""Heat source data: the Quatt integration (marcoboers/home-assistant-quatt), found automatically.

The Quatt integration gives its entities unique ids of the form `<hub>:<device>:<key>`, e.g.
`…:cic:qc.supervisoryControlMode`. Hybrid Master looks them up in the entity registry by that
key, so nothing has to be picked by hand. What it uses them for:

- information (status, sensors, Analytics): Quatt mode, supply/return temperature, flow,
  heat pump and boiler heat power, COP;
- fallbacks: the outdoor temperature, and COP / electricity / gas price for the economic boost,
  when those are not set explicitly;
- the heat loss of the house in W/K: heat delivered ÷ (indoor − outdoor), per day.

Pure functions; the manager reads the registry and the states.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any

QUATT_PLATFORM = "quatt"

# Role -> Quatt sensor keys, in order of preference (the end of the entity's unique id).
QUATT_ROLES: dict[str, tuple[str, ...]] = {
    "mode": ("qc.supervisoryControlMode",),
    "supply_temp": ("flowMeter.waterSupplyTemperature", "hc.distributionSystemSupplyTemperature"),
    "return_temp": ("hp1.temperatureWaterIn",),
    "flow_rate": ("qc.flowRateFiltered",),
    "heat_power": ("computedHeatPower",),
    "boiler_heat_power": ("boiler.computedBoilerHeatPower",),
    "electric_power": ("computedPowerInput",),
    "cop": ("computedQuattCop", "computedCop"),
    "outdoor_temp": ("hp1.temperatureOutside", "temperatureOutside"),
    "boiler_flame": ("boiler.otFbFlameOn", "boilerOn"),
    "electricity_price": ("qc.electricityPriceUsed", "electricityPrice"),
    "gas_price": ("qc.gasPriceUsed", "gasPrice"),
}

# qc.supervisoryControlMode (Quatt's own enum)
MODE_NAMES: dict[int, str] = {
    0: "standby",
    1: "standby_heating",
    2: "heat_pump",
    3: "heat_pump_and_boiler",
    4: "boiler",
    5: "chill_circulation",
    6: "chill_cooling",
    95: "pump_protection",
    96: "antifreeze",
    97: "antifreeze",
    98: "antifreeze",
    99: "fault",
}
BOILER_MODES = {3, 4}

_UNAVAILABLE = {"unavailable", "unknown", "none", ""}


def discover_quatt_entities(entries: Iterable[tuple[str, str, str | None]]) -> dict[str, str]:
    """Role -> entity_id, from (entity_id, platform, unique_id) registry entries."""
    by_key: dict[str, str] = {}
    for entity_id, platform, unique_id in entries:
        if platform != QUATT_PLATFORM or not unique_id:
            continue
        key = unique_id.rsplit(":", 1)[-1]
        by_key.setdefault(key, entity_id)
    found: dict[str, str] = {}
    for role, keys in QUATT_ROLES.items():
        for key in keys:
            if key in by_key:
                found[role] = by_key[key]
                break
    return found


@dataclass
class HeatSourceReading:
    """Current values (None when unknown)."""

    mode: int | None = None
    mode_name: str | None = None
    supply_temp: float | None = None
    return_temp: float | None = None
    flow_rate: float | None = None
    heat_power: float | None = None
    boiler_heat_power: float | None = None
    electric_power: float | None = None
    cop: float | None = None
    outdoor_temp: float | None = None
    boiler_flame: bool | None = None
    electricity_price: float | None = None
    gas_price: float | None = None

    @property
    def total_heat_power(self) -> float | None:
        """Heat pump plus boiler, in W."""
        if self.heat_power is None and self.boiler_heat_power is None:
            return None
        return (self.heat_power or 0.0) + (self.boiler_heat_power or 0.0)

    @property
    def boiler_active(self) -> bool | None:
        """The boiler burns gas now (mode 3/4 or flame on)."""
        if self.mode is not None:
            return self.mode in BOILER_MODES or bool(self.boiler_flame)
        return self.boiler_flame

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["total_heat_power"] = self.total_heat_power
        data["boiler_active"] = self.boiler_active
        return data


def _number(state: Any) -> float | None:
    if state is None:
        return None
    raw = str(getattr(state, "state", "")).strip().lower()
    if raw in _UNAVAILABLE:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def read_heat_source(get_state: Callable[[str], Any], entities: dict[str, str]) -> HeatSourceReading:
    """Read the current values of the discovered entities."""

    def num(role: str) -> float | None:
        eid = entities.get(role)
        return _number(get_state(eid)) if eid else None

    reading = HeatSourceReading(
        supply_temp=num("supply_temp"),
        return_temp=num("return_temp"),
        flow_rate=num("flow_rate"),
        heat_power=num("heat_power"),
        boiler_heat_power=num("boiler_heat_power"),
        electric_power=num("electric_power"),
        cop=num("cop"),
        outdoor_temp=num("outdoor_temp"),
        electricity_price=num("electricity_price"),
        gas_price=num("gas_price"),
    )
    mode = num("mode")
    if mode is not None:
        reading.mode = int(mode)
        reading.mode_name = MODE_NAMES.get(reading.mode, "other")
    flame_eid = entities.get("boiler_flame")
    if flame_eid:
        flame = get_state(flame_eid)
        raw = str(getattr(flame, "state", "")).lower() if flame is not None else ""
        reading.boiler_flame = {"on": True, "off": False}.get(raw)
    return reading


# ---- heat loss -------------------------------------------------------------------------------

# A gap longer than this between two cycles (restart, outage) is not integrated.
_MAX_STEP = timedelta(minutes=15)
# A day needs at least this many kelvin-hours (indoor − outdoor) for a meaningful figure.
_MIN_DEGREE_HOURS_DAY = 24.0
_MIN_DEGREE_HOURS_TODAY = 4.0


@dataclass
class HeatLossState:
    """Per day: heat delivered (Wh) and kelvin-hours (K·h) of indoor − outdoor."""

    day: date | None = None
    heat_wh: float = 0.0
    degree_hours: float = 0.0
    last_tick: datetime | None = None
    yesterday_w_per_k: float | None = None
    yesterday_heat_kwh: float | None = None


def update_heat_loss(
    state: HeatLossState,
    now: datetime,
    heat_power_w: float | None,
    indoor: float | None,
    outdoor: float | None,
) -> None:
    """Integrate one cycle; at a new day the finished day becomes `yesterday`."""
    today = now.date()
    if state.day != today:
        if state.day is not None:
            state.yesterday_heat_kwh = round(state.heat_wh / 1000, 2)
            state.yesterday_w_per_k = (
                round(state.heat_wh / state.degree_hours, 1) if state.degree_hours >= _MIN_DEGREE_HOURS_DAY else None
            )
        state.day = today
        state.heat_wh = 0.0
        state.degree_hours = 0.0
        state.last_tick = None
    previous, state.last_tick = state.last_tick, now
    if previous is None or heat_power_w is None or indoor is None or outdoor is None:
        return
    step = now - previous
    if step <= timedelta(0) or step > _MAX_STEP:
        return
    hours = step.total_seconds() / 3600
    state.heat_wh += max(0.0, heat_power_w) * hours
    state.degree_hours += (indoor - outdoor) * hours


def today_w_per_k(state: HeatLossState) -> float | None:
    """Running estimate for today (None until enough data)."""
    if state.degree_hours < _MIN_DEGREE_HOURS_TODAY:
        return None
    return round(state.heat_wh / state.degree_hours, 1)
