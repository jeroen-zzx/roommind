/**
 * Fork extension: the panel lives under the integration's domain (`/roommind` upstream,
 * the fork's own domain in the fork). Links and navigation take the base from the current URL
 * instead of a fixed `/roommind`, so the frontend works under any domain.
 */
export function panelBase(pathname: string = location.pathname): string {
  const first = pathname.split("/")[1];
  return first ? `/${first}` : "/roommind";
}

/** Absolute panel URL for a sub path such as `/settings/presence` ("" = the panel's start). */
export function panelUrl(sub = "", pathname?: string): string {
  return `${panelBase(pathname)}${sub}`;
}

/**
 * Whether an entity's platform is RoomMind itself: `roommind` upstream, the fork's own domain in
 * the fork. By name, as a user who may not see the panel has no panel to read the domain from.
 */
export function isRoomMindPlatform(platform: string | undefined): boolean {
  return /^roommind(_|$)/.test(platform ?? "");
}

interface PanelInfo {
  url_path?: string;
  config?: { _panel_custom?: { name?: string } } | null;
}

/**
 * Panel base for code outside the panel (the dashboard card): the registered RoomMind panel
 * from `hass.panels`, whatever its URL path.
 */
export function panelBaseFromHass(hass: object): string {
  // `panels` is part of Home Assistant's frontend object but not of RoomMind's HomeAssistant type
  const panels = (hass as { panels?: Record<string, PanelInfo> }).panels ?? {};
  const panel = Object.values(panels).find(
    (p) => p.config?._panel_custom?.name === "roommind-panel",
  );
  return panel?.url_path ? `/${panel.url_path}` : "/roommind";
}
