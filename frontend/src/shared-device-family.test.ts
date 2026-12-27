// @vitest-environment happy-dom
/** Fork extension: devices for several rooms are set up by administrators (docs/fork.md 6b). */
import { afterEach, expect, test, vi } from "vitest";
import "./roommind-panel";
import type { HomeAssistant } from "./types";

afterEach(() => document.body.replaceChildren());

function openPanel(is_admin: boolean) {
  const callWS = vi.fn(async () => ({ rooms: {}, settings: {} }));
  const el = document.createElement("roommind-panel");
  Object.assign(el, {
    hass: {
      language: "en",
      user: { is_admin },
      states: {},
      areas: {},
      entities: {},
      devices: {},
      config: { unit_system: { temperature: "°C" } },
      locale: {},
      callWS,
    } as unknown as HomeAssistant,
    route: { prefix: "/roommind", path: "" },
  });
  document.body.append(el);
  const notices: string[] = [];
  el.addEventListener("hass-notification", (e) =>
    notices.push((e as CustomEvent<{ message: string }>).detail.message),
  );
  return { el, notices };
}

test.each([
  [false, 1],
  [true, 0],
])("opening a shared device as administrator %s gives %i notice(s)", (isAdmin, count) => {
  const { el, notices } = openPanel(isAdmin);
  el.dispatchEvent(new CustomEvent("open-shared-device", { detail: { entityId: "climate.x" } }));
  expect(notices).toHaveLength(count);
});
