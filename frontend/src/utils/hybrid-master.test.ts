import { describe, expect, it } from "vitest";
import {
  DEFAULT_HYBRID_MASTER,
  circulationRooms,
  climateInSameArea,
  hybridForSave,
  hybridWrittenEntities,
  hybridWrittenFrom,
  sensorChoiceTrvs,
  setHybridSettings,
  usedHybridEntities,
  withHybridDefaults,
  withTrvSensor,
} from "./hybrid-master";
import type { RoomConfig } from "../types";

describe("withHybridDefaults", () => {
  it("starts in dry-run when nothing is stored", () => {
    expect(withHybridDefaults(undefined)).toEqual(DEFAULT_HYBRID_MASTER);
    expect(withHybridDefaults(undefined).dry_run).toBe(true);
  });

  it("keeps a stored dry_run off and fills nested defaults", () => {
    const cfg = withHybridDefaults({ enabled: true, escalation: { base_step: 0.3 } });
    expect(cfg.dry_run).toBe(false);
    expect(cfg.escalation.base_step).toBe(0.3);
    expect(cfg.escalation.boost_step).toBe(1);
    expect(cfg.economic_boost.gas_price_unit).toBe("eur_per_m3");
  });

  it("does not share arrays with the stored value", () => {
    const stored = { master_zone_trvs: ["climate.a"] };
    withHybridDefaults(stored).master_zone_trvs.push("climate.b");
    expect(stored.master_zone_trvs).toEqual(["climate.a"]);
  });
});

describe("usedHybridEntities / hybridForSave", () => {
  it("collects every entity in use and cleans empties for saving", () => {
    const cfg = withHybridDefaults({
      master_thermostat: "climate.master",
      master_zone_trvs: ["climate.living", ""],
      demand_groups: [{ name: "fast", delta: 0.3, trvs: ["climate.bed", ""] }],
      outdoor_temp_sensor: "",
    });
    expect([...usedHybridEntities(cfg)].sort()).toEqual(
      ["", "climate.bed", "climate.living", "climate.master"].sort(),
    );
    const out = hybridForSave(cfg);
    expect(out.master_zone_trvs).toEqual(["climate.living"]);
    expect(out.demand_groups[0].trvs).toEqual(["climate.bed"]);
    expect(out.outdoor_temp_sensor).toBeNull();
  });
});

describe("one controller per device", () => {
  it("lists master and zone TRVs only while enabled", () => {
    const raw = { enabled: true, master_thermostat: "climate.m", master_zone_trvs: ["climate.z"] };
    expect([...hybridWrittenFrom(raw)].sort()).toEqual(["climate.m", "climate.z"]);
    expect(hybridWrittenFrom({ ...raw, enabled: false }).size).toBe(0);
    setHybridSettings(raw);
    expect(hybridWrittenEntities().has("climate.z")).toBe(true);
    setHybridSettings(undefined);
    expect(hybridWrittenEntities().size).toBe(0);
  });

  it("finds climate entities in the master's area via entity or device", () => {
    const entities = {
      "climate.m": { area_id: "living" },
      "climate.a": { area_id: null, device_id: "d1" },
      "climate.b": { area_id: "bedroom" },
      "sensor.x": { area_id: "living" },
      "climate.roommind_living": { area_id: "living" },
    };
    const devices = { d1: { area_id: "living" } };
    expect(climateInSameArea("climate.m", entities, devices)).toEqual(["climate.a"]);
    expect(climateInSameArea("climate.none", entities, devices)).toEqual([]);
  });
});

describe("circulation", () => {
  it("has defaults and no excluded rooms", () => {
    const raw = { enabled: true, circulation: { exclude_rooms: ["bed"] } };
    expect(withHybridDefaults({}).circulation.exclude_rooms).toEqual([]);
    expect(withHybridDefaults(raw).circulation.open_delay_minutes).toBe(5);
    expect(withHybridDefaults(raw).circulation.min_open).toBe(2);
    expect(hybridForSave(withHybridDefaults(raw)).circulation.exclude_rooms).toEqual(["bed"]);
  });

  it("finds the rooms that can take part, like the backend", () => {
    const room = (id: string, extra = {}) => ({
      devices: [{ entity_id: `climate.${id}`, type: "trv" }],
      ...extra,
    });
    const rooms = {
      bed: room("bed"),
      garden: room("garden", { is_outdoor: true }),
      office: room("office", { climate_control_enabled: false }),
      server: room("server", { climate_mode: "cool_only" }),
      living: room("living"),
      zone: room("zone"),
      landing: { devices: [{ entity_id: "climate.ac", type: "ac" }] },
    } as unknown as Record<string, RoomConfig>;
    const cfg = withHybridDefaults({
      basis_room: "living",
      master_zone_trvs: ["climate.zone"],
      circulation: { exclude_rooms: ["bed"] },
    });
    expect(circulationRooms(cfg, rooms)).toEqual([{ areaId: "bed", trvs: ["climate.bed"] }]);
  });
});

describe("room demand", () => {
  it("is on by default with a minimum heating power", () => {
    const cfg = withHybridDefaults({ enabled: true, room_demand: { exclude_rooms: ["living"] } });
    expect(cfg.room_demand).toEqual({
      enabled: true,
      min_power: 10,
      min_rooms: 1,
      min_total_power: 0,
      exclude_rooms: ["living"],
    });
    expect(withHybridDefaults({}).circulation.min_flow_lph).toBe(0);
    expect(withHybridDefaults({}).circulation.only_while_heating).toBe(true);
    expect(withHybridDefaults({}).circulation.open_setpoint).toBeNull();
  });
});

describe("basis room", () => {
  it("defaults to none and keeps a stored room", () => {
    expect(withHybridDefaults({}).basis_room).toBeNull();
    expect(withHybridDefaults({ basis_room: "living_room" }).basis_room).toBe("living_room");
  });

  it("saves an empty choice as null", () => {
    const cfg = { ...withHybridDefaults({ enabled: true }), basis_room: "" };
    expect(hybridForSave(cfg).basis_room).toBeNull();
  });
});

describe("temperature sensor per TRV", () => {
  const rooms = {
    bed: {
      devices: [
        { entity_id: "climate.bed", type: "trv" },
        { entity_id: "climate.zone", type: "trv" },
        { entity_id: "climate.airco", type: "ac" },
      ],
    },
  } as unknown as Record<string, RoomConfig>;

  it("lists each TRV once: master zone, rooms, then choices without a room", () => {
    const cfg = withHybridDefaults({
      master_zone_trvs: ["climate.zone"],
      trv_sensors: [
        { entity_id: "climate.gone", sensor: "room" },
        { entity_id: "climate.bed", sensor: "room" },
      ],
    });
    expect(sensorChoiceTrvs(cfg, rooms)).toEqual([
      { entityId: "climate.zone", areaId: null },
      { entityId: "climate.bed", areaId: "bed" },
      { entityId: "climate.gone", areaId: null },
    ]);
  });

  it("replaces and removes a choice, and saves none without a sensor", () => {
    const room = withTrvSensor([], "climate.bed", "room");
    const other = withTrvSensor(room, "climate.bed", "sensor.bed");
    expect(other).toEqual([{ entity_id: "climate.bed", sensor: "sensor.bed" }]);
    expect(withTrvSensor(other, "climate.bed", null)).toEqual([]);
    const cfg = withHybridDefaults({ trv_sensors: [{ entity_id: "climate.bed", sensor: "" }] });
    expect(hybridForSave(cfg).trv_sensors).toEqual([]);
    expect(withHybridDefaults({}).trv_sensors).toEqual([]);
  });
});
