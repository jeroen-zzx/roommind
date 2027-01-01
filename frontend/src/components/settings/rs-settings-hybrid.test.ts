// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";
import "./rs-settings-hybrid";
import type { RsSettingsHybrid } from "./rs-settings-hybrid";
import type { HomeAssistant, HybridMasterSettings, RoomConfig } from "../../types";
import { withHybridDefaults } from "../../utils/hybrid-master";

afterEach(() => document.body.replaceChildren());

const ROOMS = {
  bed: { devices: [{ entity_id: "climate.bed", type: "trv" }] },
} as unknown as Record<string, RoomConfig>;

/** The page with settings that follow its own changes, as rs-settings.ts does. */
async function page(raw: object, metadata: object = {}) {
  const decision = { active: false, reason: "idle", demanding_entities: [], metadata };
  const el = document.createElement("rs-settings-hybrid") as RsSettingsHybrid;
  el.hass = {
    language: "nl",
    locale: { language: "nl", number_format: "language" },
    config: { unit_system: { temperature: "°C" } },
    areas: { bed: { name: "Slaapkamer" } },
    states: {
      "climate.bed": { attributes: { friendly_name: "Kraan bed", current_temperature: 19.3 } },
      "sensor.bed": { attributes: { friendly_name: "Meter bed" } },
    },
    callWS: vi.fn(() => Promise.resolve({ running: true, decision })),
  } as unknown as HomeAssistant;
  el.rooms = ROOMS;
  el.hybridMaster = withHybridDefaults(raw);
  const saved: HybridMasterSettings["trv_sensors"][] = [];
  el.addEventListener("setting-changed", (e) => {
    el.hybridMaster = (e as CustomEvent).detail.value as HybridMasterSettings;
    saved.push(el.hybridMaster.trv_sensors);
  });
  document.body.append(el);
  await new Promise((r) => setTimeout(r));
  await el.updateComplete;
  const row = () =>
    [...el.shadowRoot!.querySelectorAll(".radiator")].find((r) =>
      r.querySelector("ha-list-item[value=own]"),
    )!;
  const choose = async (value: string) => {
    const select = row().querySelector("ha-select")!;
    select.dispatchEvent(new CustomEvent("selected", { detail: { value } }));
    await el.updateComplete;
  };
  return { el, saved, row, choose };
}

test("choosing the room sensor is stored, the own sensor is not", async () => {
  const { saved, choose } = await page({});
  await choose("room");
  await choose("own");
  expect(saved).toEqual([[{ entity_id: "climate.bed", sensor: "room" }], []]);
});

test("another sensor is stored once it is picked", async () => {
  const { el, saved, row, choose } = await page({});
  await choose("other");
  expect(saved).toEqual([]);
  const picker = row().querySelector("ha-entity-picker")!;
  picker.dispatchEvent(new CustomEvent("value-changed", { detail: { value: "sensor.bed" } }));
  await el.updateComplete;
  expect(saved).toEqual([[{ entity_id: "climate.bed", sensor: "sensor.bed" }]]);
  expect(row().querySelector("ha-entity-picker")).not.toBeNull();
});

test("shows what was sent next to what the TRV shows, and devices that do not exist", async () => {
  const { el, row } = await page(
    { enabled: true, trv_sensors: [{ entity_id: "climate.bed", sensor: "room" }] },
    {
      trv_sensors: { "climate.bed": { state: "active", source: "sensor.bed", value: 19.2 } },
      missing_entities: ["climate.gone"],
    },
  );
  const text = row().textContent!.replace(/\s+/g, " ");
  expect(text).toContain("Regelt op Meter bed: gestuurd 19,2 °C, de kraan toont 19,3 °C.");
  expect(el.shadowRoot!.querySelector(".status")!.textContent).toContain("climate.gone");
});

test("a room can be kept out of the circulation and put back; without rooms it warns", async () => {
  const { el } = await page({ circulation: { min_open: 1, trvs: ["climate.old"] } });
  const row = () => el.shadowRoot!.querySelector(".circ-room")!;
  const text = () => el.shadowRoot!.textContent!;
  const flip = async (on: boolean) => {
    row().dispatchEvent(new CustomEvent("toggle-changed", { detail: on }));
    await el.updateComplete;
  };
  const none = "Er is geen radiator die open mag";
  expect(text()).not.toContain(none);
  await flip(true);
  expect(el.hybridMaster.circulation.exclude_rooms).toEqual(["bed"]);
  expect(text()).toContain(none);
  await flip(false);
  expect(el.hybridMaster.circulation.exclude_rooms).toEqual([]);
});
