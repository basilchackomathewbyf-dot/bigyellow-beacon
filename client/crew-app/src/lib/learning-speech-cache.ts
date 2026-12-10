import * as content from "@/api/endpoints/content";

type SpeechMode = "full" | "summary";

type CacheEntry = {
  promise: Promise<Blob>;
  blob?: Blob;
};

const cache = new Map<string, CacheEntry>();

export function learningSpeechCacheKey(learningId: string, lang: string, mode: SpeechMode): string {
  return `${learningId}:${lang}:${mode}`;
}

/** Start speech fetch early; safe to call multiple times. */
export function prefetchLearningSpeech(
  learningId: string,
  lang: string,
  mode: SpeechMode = "full",
): Promise<Blob> {
  const key = learningSpeechCacheKey(learningId, lang, mode);
  const existing = cache.get(key);
  if (existing) return existing.promise;

  const promise = content.learningSpeech(learningId, lang, mode).then((blob) => {
    const entry = cache.get(key);
    if (entry) entry.blob = blob;
    return blob;
  });

  promise.catch(() => {
    cache.delete(key);
  });

  cache.set(key, { promise });
  return promise;
}

/** Returns cached or in-flight speech; fetches if not prefetched. */
export async function getLearningSpeech(
  learningId: string,
  lang: string,
  mode: SpeechMode = "full",
): Promise<Blob> {
  const key = learningSpeechCacheKey(learningId, lang, mode);
  const entry = cache.get(key);
  if (entry?.blob) return entry.blob;
  if (entry) return entry.promise;
  return prefetchLearningSpeech(learningId, lang, mode);
}

export function clearLearningSpeechCache(learningId?: string): void {
  if (!learningId) {
    cache.clear();
    return;
  }
  for (const key of cache.keys()) {
    if (key.startsWith(`${learningId}:`)) cache.delete(key);
  }
}