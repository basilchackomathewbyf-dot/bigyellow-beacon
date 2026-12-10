import type { LearningInput } from "@/api/types";

/** Query for royalty-free image search; reviewers still must upload licensed media. */
export function buildLearningImageSearchQuery(
  form: Pick<LearningInput, "title" | "context" | "situation" | "tags">,
): string {
  const tags = form.tags ?? {};
  const parts = [
    form.title?.trim(),
    tags.tool?.trim(),
    tags.area?.trim(),
    tags.situation?.trim(),
    form.situation?.trim().split(/\s+/).slice(0, 12).join(" "),
  ].filter(Boolean);
  const base = parts.length > 0 ? parts.join(" ") : "maritime ship safety";
  return `${base} maritime safety training`;
}

export function googleImagesSearchUrl(query: string): string {
  const q = (query || "maritime ship safety").trim();
  return `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(q)}`;
}