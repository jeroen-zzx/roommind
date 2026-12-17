/// <reference types="vite/client" />
/**
 * Fork extension: every <ha-select> must get its choices as `.options`. Since HA 2026.x the
 * element renders from that list; slotted <ha-list-item>s alone show up as one block of text
 * with nothing to pick (found live in the radiator type list, hybrid.4).
 */
import { describe, expect, it } from "vitest";

const SOURCES = import.meta.glob(["../**/*.ts", "!../**/*.test.ts"], {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("ha-select", () => {
  it("always gets its choices as .options", () => {
    const missing: string[] = [];
    for (const [file, text] of Object.entries(SOURCES)) {
      for (const match of text.matchAll(/<ha-select\s([\s\S]*?)>/g)) {
        if (!match[1].includes(".options=")) {
          missing.push(`${file}:${text.slice(0, match.index).split("\n").length}`);
        }
      }
    }
    expect(Object.keys(SOURCES).length).toBeGreaterThan(50);
    expect(missing).toEqual([]);
  });
});
