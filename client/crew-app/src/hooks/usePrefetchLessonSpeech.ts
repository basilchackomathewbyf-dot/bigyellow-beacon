import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import type { Learning } from "@/api/types";
import { normalizeCrewLanguage } from "@/lib/languages";
import { prefetchLearningSpeech } from "@/lib/learning-speech-cache";

/** Warm Gemini TTS while the lesson screen is open so Listen can play immediately. */
export function usePrefetchLessonSpeech(
  learning: Learning | undefined,
  mode: "full" | "summary" = "full",
): void {
  const { i18n } = useTranslation();

  useEffect(() => {
    if (!learning?.id) return;
    const lang = normalizeCrewLanguage(i18n.language);
    prefetchLearningSpeech(learning.id, lang, mode).catch(() => {
      /* fallback to browser TTS or retry on Listen */
    });
  }, [learning?.id, i18n.language, mode]);
}