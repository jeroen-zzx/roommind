import { describe, expect, test, vi } from "vitest";
import type { HomeAssistant } from "../types";
import { canEditSection, canManage, showAdminOnly } from "./family";

const user = (is_admin: boolean) => ({ user: { is_admin }, language: "nl" }) as HomeAssistant;

describe("canManage", () => {
  test("administrators only", () => {
    expect(canManage(user(true))).toBe(true);
    expect(canManage(user(false))).toBe(false);
  });

  test("no hass or no user manages nothing", () => {
    expect(canManage(undefined)).toBe(false);
    expect(canManage({} as HomeAssistant)).toBe(false);
  });
});

describe("canEditSection", () => {
  test("administrators open every dialog, also on a room not set up yet", () => {
    for (const section of ["schedule", "temperatures", "devices", "sensors", "covers"]) {
      expect(canEditSection(user(true), section, false)).toBe(true);
    }
  });

  test("others open only the targets of a room RoomMind has", () => {
    expect(canEditSection(user(false), "temperatures", true)).toBe(true);
    expect(canEditSection(user(false), "temperatures", false)).toBe(false);
    for (const section of [
      "schedule",
      "price",
      "manual",
      "devices",
      "sensors",
      "presence",
      "covers",
      "heatSource",
    ]) {
      expect(canEditSection(user(false), section, true)).toBe(false);
    }
  });
});

describe("showAdminOnly", () => {
  test("shows Home Assistant's toast in the user's language", () => {
    const el = new EventTarget();
    const seen = vi.fn();
    el.addEventListener("hass-notification", (e) => seen((e as CustomEvent).detail.message));
    showAdminOnly(el as HTMLElement, user(false));
    expect(seen).toHaveBeenCalledWith("Alleen beheerders kunnen dit wijzigen.");
  });
});
