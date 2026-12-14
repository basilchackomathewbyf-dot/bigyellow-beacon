import { USE_MOCK } from "../config";
import { ApiError, request } from "../client";
import { mock } from "../mock/db";
import type { Learning, LearningDraft, LearningInput, MediaGenerateResponse, MediaItem } from "../types";

// GET /learnings
export async function listLearnings(): Promise<Learning[]> {
  if (USE_MOCK) return mock.listLearnings();
  const res = await request<Learning[] | { items: Learning[]; learnings: Learning[] }>("GET", "/learnings");
  return Array.isArray(res) ? res : (res as any)?.items ?? (res as any)?.learnings ?? [];
}

// GET /learnings/{id}
export function getLearning(id: string): Promise<Learning> {
  return USE_MOCK ? mock.getLearning(id) : request("GET", `/learnings/${id}`);
}

const DRAFT_RETRY_ATTEMPTS = 3;
const DRAFT_RETRY_DELAY_MS = [1200, 2400];

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function draftErrorRetryable(e: unknown): boolean {
  if (e instanceof ApiError) {
    if (e.status === 401 || e.status === 403 || e.status === 422) return false;
    return e.status === 408 || e.status === 429 || e.status >= 500;
  }
  return true;
}

async function postDraftLearning(ticket_id?: string): Promise<LearningDraft> {
  return request("POST", "/learnings/draft", { body: { ticket_id } });
}

// POST /learnings/draft — up to 3 attempts on transient AI / gateway errors
export async function draftLearning(ticket_id?: string): Promise<LearningDraft> {
  if (USE_MOCK) return mock.draftLearning(ticket_id);
  let lastError: unknown;
  for (let attempt = 1; attempt <= DRAFT_RETRY_ATTEMPTS; attempt++) {
    try {
      return await postDraftLearning(ticket_id);
    } catch (e) {
      lastError = e;
      if (attempt >= DRAFT_RETRY_ATTEMPTS || !draftErrorRetryable(e)) throw e;
      await sleep(DRAFT_RETRY_DELAY_MS[attempt - 1] ?? 2000);
    }
  }
  throw lastError;
}

// POST /learnings
export function createLearning(input: LearningInput): Promise<Learning> {
  return USE_MOCK ? mock.createLearning(input) : request("POST", "/learnings", { body: input });
}

// PATCH /learnings/{id}
export function updateLearning(id: string, patch: Partial<Learning>): Promise<Learning> {
  return USE_MOCK ? mock.patchLearning(id, patch) : request("PATCH", `/learnings/${id}`, { body: patch });
}

// POST /learnings/media/generate
export async function generateLearningMedia(input: {
  title?: string;
  context?: string;
  situation?: string;
  tags?: Record<string, string | undefined>;
  count?: number;
  /** Stability-only key-values (API key must be in shore .env: STABILITY_AI_API_KEY) */
  stability_options?: Record<string, string | number | undefined>;
}): Promise<MediaGenerateResponse> {
  if (USE_MOCK) {
    const ts = Date.now();
    return {
      items: [0, 1, 2].map((i) => ({
        id: `mock-gemini-${ts}-${i}`,
        kind: "image" as const,
        url: `https://picsum.photos/seed/beacon-${ts}-${i}/1280/720`,
        bytes: 320_000,
        primary: false,
        origin: "gemini-image",
      })),
      model: "gemini/mock",
      ai_generated: true,
      available: true,
      generated_at: new Date().toISOString(),
    };
  }
  return request("POST", "/learnings/media/generate", { body: input });
}

export async function generateLearningVideo(input: {
  title?: string;
  context?: string;
  situation?: string;
}): Promise<{ item: MediaItem; model?: string; ai_generated: boolean }> {
  return request("POST", "/learnings/media/generate-video", { body: input });
}

// POST /learnings/{id}/media (multipart)
export async function uploadLearningMedia(id: string, file: File, meta: Omit<MediaItem, "id" | "url">): Promise<MediaItem> {
  if (USE_MOCK) {
    const url = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Could not read media"));
      reader.onerror = () => reject(new Error("Could not read media"));
      reader.readAsDataURL(file);
    });
    return { ...meta, id: crypto.randomUUID(), url };
  }
  const form = new FormData();
  form.append("file", file);
  form.append("meta", JSON.stringify(meta));
  return request("POST", `/learnings/${id}/media`, { form });
}

// POST /learnings/{id}/publish
export function publishLearning(id: string): Promise<Learning> {
  return USE_MOCK ? mock.publishLearning(id) : request("POST", `/learnings/${id}/publish`);
}

// POST /learnings/{id}/retract
export function retractLearning(id: string): Promise<Learning> {
  return USE_MOCK ? mock.retractLearning(id) : request("POST", `/learnings/${id}/retract`);
}
