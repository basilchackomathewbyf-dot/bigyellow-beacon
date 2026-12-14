export const CONTEXT_POINT_SLOTS = 3;
export const SITUATION_POINT_SLOTS = 4;

/** Split stored newline / bullet text into fixed slots for editors. */
export function parseLearningPoints(text: string | string[] | null | undefined, slots: number): string[] {
  const raw = Array.isArray(text) ? text.join("\n") : text || "";
  const lines = raw
    .split(/\n+/)
    .map((line) => line.replace(/^[-•*]\s*/, "").trim())
    .filter(Boolean);
  const out = lines.slice(0, slots);
  while (out.length < slots) out.push("");
  return out;
}

export function formatLearningPoints(points: string[]): string {
  return points.map((p) => p.trim()).filter(Boolean).join("\n");
}

export function learningPointLines(text: string | string[] | undefined | null): string[] {
  const raw = Array.isArray(text) ? text.join("\n") : text;
  if (!raw?.trim()) return [];
  return raw
    .split(/\n+/)
    .map((line) => line.replace(/^[-•*]\s*/, "").trim())
    .filter(Boolean);
}