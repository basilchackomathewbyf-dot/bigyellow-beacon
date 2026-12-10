export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? "https://shore-api.example.run.app/api/v1";

/** Resolve /media/... paths against the shore origin (not the dashboard host). */
export function mediaUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  if (url.startsWith("blob:") || url.startsWith("data:")) return url;
  const origin = API_BASE_URL.replace(/\/api\/v1\/?$/, "").replace(/\/+$/, "");
  const path = url.match(/\/media\/[^?#]+/);
  if (path) return `${origin}${path[0]}`;
  if (url.startsWith("http://") || url.startsWith("https://")) return url;
  return url;
}

export const USE_MOCK: boolean = (import.meta.env.VITE_USE_MOCK ?? "true") === "true";

export const EDGE_HEALTH_URL: string =
  import.meta.env.VITE_EDGE_HEALTH_URL ?? "http://127.0.0.1:8000/healthz";

export const POLL_INTERVAL_MS = 10_000;
export const TOKEN_KEY = "beacon.token";
export const USER_KEY = "beacon.user";
