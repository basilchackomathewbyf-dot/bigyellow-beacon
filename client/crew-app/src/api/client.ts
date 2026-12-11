import { API_BASE_URL } from "./config";
import { unreachableApiMessage } from "@/lib/connectivity";
import { ApiError } from "./types";

const KEY = "beacon.session";
let token: string | null = null;
try {
  if (typeof window !== "undefined") {
    const raw = localStorage.getItem(KEY);
    if (raw) {
      token = (JSON.parse(raw) as { token?: string }).token ?? null;
    }
  }
} catch {}

export const setAuthToken = (t: string | null) => { token = t; };
export const getAuthToken = () => token;

const uuid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

export function buildUrl(path: string): string {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const base = API_BASE_URL.replace(/\/+$/, "");
  const full = `${base}${cleanPath}`;
  if (full.startsWith("http://") || full.startsWith("https://")) {
    return full;
  }
  const origin =
    typeof window !== "undefined"
      ? window.location.origin
      : (typeof process !== "undefined" && process.env?.INTERNAL_ORIGIN) || "http://127.0.0.1";
  return new URL(full, origin).toString();
}

/** Thin fetch wrapper used when USE_MOCK is false. */
export async function api<T>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (method !== "GET") headers["Idempotency-Key"] = uuid();
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(buildUrl(path), { method, headers, body: payload });
  } catch {
  // #region agent log
  if (path.includes("learnings") && typeof fetch !== "undefined") {
    fetch("http://127.0.0.1:7508/ingest/803fa909-faea-4320-be29-e54cd9b4fee7", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Debug-Session-Id": "c88c5d" },
      body: JSON.stringify({
        sessionId: "c88c5d",
        runId: "pre-fix",
        hypothesisId: "H1",
        location: "client.ts:api",
        message: "crew API network error",
        data: { path, method },
        timestamp: Date.now(),
      }),
    }).catch(() => {});
  }
  // #endregion
    throw new ApiError(0, unreachableApiMessage());
  }
  if (!res.ok) {
  // #region agent log
  if (path.includes("learnings") && typeof fetch !== "undefined") {
    fetch("http://127.0.0.1:7508/ingest/803fa909-faea-4320-be29-e54cd9b4fee7", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Debug-Session-Id": "c88c5d" },
      body: JSON.stringify({
        sessionId: "c88c5d",
        runId: "pre-fix",
        hypothesisId: "H1",
        location: "client.ts:api",
        message: "crew API error",
        data: { path, method, status: res.status },
        timestamp: Date.now(),
      }),
    }).catch(() => {});
  }
  // #endregion
    const text = await res.text();
    let message = text;
    let code: string | undefined;
    try {
      const parsed = JSON.parse(text) as { error?: string; detail?: unknown };
      const detail = parsed.detail;
      if (detail && typeof detail === "object" && detail !== null) {
        const d = detail as { error?: string; code?: string };
        message = d.error || message;
        code = d.code;
      } else {
        message = parsed.error || (typeof detail === "string" ? detail : text);
      }
    } catch {}
    throw new ApiError(res.status, message, code);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** GET binary response (e.g. learning TTS WAV). */
export async function apiBlob(path: string): Promise<Blob> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(buildUrl(path), { method: "GET", headers });
  } catch {
    throw new ApiError(0, unreachableApiMessage());
  }
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try {
      const parsed = JSON.parse(text) as { error?: string; detail?: unknown };
      message =
        parsed.error ||
        (typeof parsed.detail === "string"
          ? parsed.detail
          : parsed.detail && typeof parsed.detail === "object" && "error" in (parsed.detail as object)
            ? String((parsed.detail as { error?: string }).error)
            : text);
    } catch {
      /* keep text */
    }
    throw new ApiError(res.status, message);
  }
  return res.blob();
}
