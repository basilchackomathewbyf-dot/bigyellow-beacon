/** Human-readable outage label with clock time and elapsed duration. */
export function formatUnreachableSince(sinceMs: number, nowMs = Date.now()): string {
  const at = new Date(sinceMs).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const elapsedMin = Math.max(0, Math.floor((nowMs - sinceMs) / 60_000));
  if (elapsedMin < 1) return `since ${at}`;
  if (elapsedMin < 60) return `since ${at} (${elapsedMin} min)`;
  const hours = Math.floor(elapsedMin / 60);
  const mins = elapsedMin % 60;
  return mins > 0 ? `since ${at} (${hours}h ${mins}m)` : `since ${at} (${hours}h)`;
}

export function unreachableApiMessage(at = Date.now()): string {
  const frame = formatUnreachableSince(at, at).replace(/^since /, "as of ");
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return `No internet on this phone (${frame})`;
  }
  return `Ship server unreachable (${frame})`;
}