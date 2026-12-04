/**
 * Fork extension: chart lines for the Hybrid Master card in the Analytics tab, built from Home
 * Assistant's own history (`history/history_during_period`) of the master thermostat, the
 * Hybrid Master sensors and an optional comparison entity.
 */

/** One state of HA's compressed history response (`s` state, `a` attributes, `lu` seconds). */
export interface HistoryState {
  s: string;
  a?: Record<string, unknown>;
  lu: number;
}

export type HistoryResponse = Record<string, HistoryState[]>;

export interface HybridChartIds {
  master: string;
  target: string;
  basis: string;
  compare?: string | null;
  /** Quatt entities by role (supply_temp, return_temp, heat_power, boiler_heat_power). */
  quatt?: Record<string, string>;
}

export type SeriesKey =
  | "setpoint"
  | "measured"
  | "target"
  | "basis"
  | "compare"
  | "supply"
  | "return"
  | "heat_power"
  | "boiler_power";

export interface HybridLine {
  key: SeriesKey;
  points: [number, number | null][];
  /** 0: temperature axis, 1: power axis (W). */
  axis: 0 | 1;
}

const QUATT_LINES: [SeriesKey, string, 0 | 1][] = [
  ["supply", "supply_temp", 0],
  ["return", "return_temp", 0],
  ["heat_power", "heat_power", 1],
  ["boiler_power", "boiler_heat_power", 1],
];

/** Entity ids to ask the history for. */
export function hybridHistoryIds(ids: HybridChartIds): string[] {
  const quatt = QUATT_LINES.map(([, role]) => ids.quatt?.[role]).filter((e): e is string => !!e);
  return [ids.master, ids.target, ids.basis, ...(ids.compare ? [ids.compare] : []), ...quatt];
}

/** Sensor entity ids for a RoomMind domain (`roommind` upstream, the fork's domain otherwise). */
export function hybridSensorIds(domain: string): { target: string; basis: string; status: string } {
  return {
    target: `sensor.${domain}_hybrid_master_target`,
    basis: `sensor.${domain}_hybrid_master_basis`,
    status: `sensor.${domain}_hybrid_master_status`,
  };
}

function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "" || typeof value === "boolean")
    return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

/** Points of one value; unknown/unavailable becomes a gap (null). */
function points(
  states: HistoryState[] | undefined,
  read: (st: HistoryState) => unknown,
): [number, number | null][] {
  return (states ?? []).map((st) => [Math.round(st.lu * 1000), toNumber(read(st))]);
}

/** The lines of the chart; lines without any value are left out. */
export function buildHybridLines(history: HistoryResponse, ids: HybridChartIds): HybridLine[] {
  const master = history[ids.master];
  const lines: HybridLine[] = [
    { key: "setpoint", axis: 0, points: points(master, (st) => st.a?.temperature) },
    { key: "measured", axis: 0, points: points(master, (st) => st.a?.current_temperature) },
    { key: "target", axis: 0, points: points(history[ids.target], (st) => st.s) },
    { key: "basis", axis: 0, points: points(history[ids.basis], (st) => st.s) },
  ];
  if (ids.compare) {
    lines.push({ key: "compare", axis: 0, points: points(history[ids.compare], (st) => st.s) });
  }
  for (const [key, role, axis] of QUATT_LINES) {
    const eid = ids.quatt?.[role];
    if (eid) lines.push({ key, axis, points: points(history[eid], (st) => st.s) });
  }
  return lines.filter((line) => line.points.some(([, v]) => v !== null));
}

/** One finished day as kept by the backend (heat_source.py); only the fields the chart needs. */
export interface HeatDayLike {
  date: string;
  w_per_k: number | null;
  hp_kwh: number;
  boiler_kwh: number;
}

export interface DayColumns {
  dates: string[];
  hp: number[];
  boiler: number[];
  wPerK: (number | null)[];
}

/** Columns for the per-day chart: the last `days` days, oldest first. */
export function dayColumns(history: HeatDayLike[], days = 30): DayColumns {
  const recent = history.filter((d) => d.date).slice(-days);
  return {
    dates: recent.map((d) => d.date),
    hp: recent.map((d) => d.hp_kwh),
    boiler: recent.map((d) => d.boiler_kwh),
    wPerK: recent.map((d) => d.w_per_k),
  };
}
