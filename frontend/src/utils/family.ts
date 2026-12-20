/**
 * RoomMind Hybrid fork: the panel is open to every Home Assistant user (`require_admin=False`
 * in `__init__.py`). Administrators manage the setup. Other users see the same pages and
 * change only what the WebSocket API lets them: a room's comfort and eco targets, its climate
 * mode and control switch (`_USER_ROOM_FIELDS` in `websocket_api.py`), and overrides. The panel
 * asks this module which parts offer changes, so a non-admin never gets a control that the
 * backend then refuses.
 */
import type { HomeAssistant } from "../types";
import { localize } from "./localize";
import { showToast } from "./toast";

/** Settings, devices, sensors, schedules, room order, removal and diagnostics. */
export function canManage(hass: HomeAssistant | undefined): boolean {
  return hass?.user?.is_admin === true;
}

/** Room page dialogs a non-admin may open: the targets (comfort and eco, not away). */
const FAMILY_SECTIONS: ReadonlySet<string> = new Set(["temperatures"]);

/**
 * Whether this user may open a room page dialog. Non-admins only on a room RoomMind already
 * has: the backend does not let them create one.
 */
export function canEditSection(
  hass: HomeAssistant | undefined,
  section: string,
  configured: boolean,
): boolean {
  return canManage(hass) || (configured && FAMILY_SECTIONS.has(section));
}

/** Tells a non-admin why nothing opened. */
export function showAdminOnly(from: HTMLElement, hass: HomeAssistant): void {
  const l = hass.language;
  showToast(from, localize("error.unauthorized", l), l);
}
