import { describe, expect, it } from "vitest";
import { formatUnreachableSince, unreachableApiMessage } from "@/lib/connectivity";

describe("formatUnreachableSince", () => {
  it("shows clock time when under one minute", () => {
    const since = Date.UTC(2026, 0, 1, 10, 30, 0);
    expect(formatUnreachableSince(since, since + 5_000)).toMatch(/^since /);
  });

  it("includes minutes after one minute", () => {
    const since = Date.UTC(2026, 0, 1, 10, 30, 0);
    expect(formatUnreachableSince(since, since + 5 * 60_000)).toContain("(5 min)");
  });
});

describe("unreachableApiMessage", () => {
  it("mentions ship server when online", () => {
    const prev = Object.getOwnPropertyDescriptor(navigator, "onLine");
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
    expect(unreachableApiMessage(1_700_000_000_000)).toContain("Ship server unreachable");
    if (prev) Object.defineProperty(navigator, "onLine", prev);
  });
});