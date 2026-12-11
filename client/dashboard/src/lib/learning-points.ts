export const CONTEXT_POINT_SLOTS = 3;
export const SITUATION_POINT_SLOTS = 4;

/** Split stored newline / bullet text into fixed slots for editors. */
export function parseLearningPoints(text: string, slots: number): string[] {
  const lines = (text || "")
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

export function learningPointLines(text: string | undefined | null): string[] {
  if (!text?.trim()) return [];
  return text
    .split(/\n+/)
    .map((line) => line.replace(/^[-•*]\s*/, "").trim())
    .filter(Boolean);
}