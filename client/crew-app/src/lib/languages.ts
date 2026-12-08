/**
 * Google Cloud Translation NMT language catalog — sync with
 * server/edge/contract/translate_languages.json
 */
import catalog from "@/data/translate_languages.json";

export type LanguageOption = {
  code: string;
  name: string;
  label: string;
  pinned?: boolean;
};

export type CrewLanguageCode = string;

export const PINNED_CREW_LANGUAGE_CODES: readonly string[] = catalog.pinned;

export const TRANSLATE_LANGUAGES: LanguageOption[] = catalog.languages.map((row) => ({
  code: row.code,
  name: row.name,
  label: row.name,
  pinned: catalog.pinned.includes(row.code),
}));

/** @deprecated use TRANSLATE_LANGUAGES pinned subset */
export const BEACON_CREW_LANGUAGES = TRANSLATE_LANGUAGES.filter((l) => l.pinned);

export const DEFAULT_CREW_LANGUAGE = "en";

const CODE_INDEX = new Map<string, LanguageOption>();
for (const row of TRANSLATE_LANGUAGES) {
  CODE_INDEX.set(row.code, row);
  CODE_INDEX.set(row.code.toLowerCase(), row);
}

const ALIASES: Record<string, string> = {
  english: "en",
  iw: "he",
  jw: "jv",
  zh: "zh-CN",
};

export function normalizeCrewLanguage(code: string | undefined | null): string {
  const raw = (code ?? "").trim();
  if (!raw) return DEFAULT_CREW_LANGUAGE;
  if (CODE_INDEX.has(raw)) return CODE_INDEX.get(raw)!.code;
  const lower = raw.toLowerCase();
  const aliased = ALIASES[lower];
  if (aliased && CODE_INDEX.has(aliased)) return aliased;
  const hit = CODE_INDEX.get(lower);
  if (hit) return hit.code;
  return DEFAULT_CREW_LANGUAGE;
}

export function languageLabel(code: string | undefined | null): string {
  const c = normalizeCrewLanguage(code);
  return CODE_INDEX.get(c)?.name ?? CODE_INDEX.get(c.toLowerCase())?.name ?? c;
}

export function crewLanguagesPayload() {
  return {
    source: catalog.source,
    languages: TRANSLATE_LANGUAGES,
    pinned: [...catalog.pinned],
    default: DEFAULT_CREW_LANGUAGE,
  };
}