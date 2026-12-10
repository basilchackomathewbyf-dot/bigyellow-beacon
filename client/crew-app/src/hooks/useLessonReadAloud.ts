import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import type { Learning } from "@/api/types";
import { normalizeCrewLanguage } from "@/lib/languages";
import { getLearningSpeech } from "@/lib/learning-speech-cache";
import {
  buildLessonSpeechChunks,
  canUseSpeechSynthesis,
  speakChunks,
  stopSpeech,
} from "@/lib/learning-speech";
import {
  getLessonSpeakingId,
  playGeminiAudioBlob,
  setLessonSpeakingId,
  useLessonSpeakingId,
} from "@/lib/learning-speech-store";

export function useLessonReadAloud() {
  const { t, i18n } = useTranslation();
  const speakingId = useLessonSpeakingId();

  const stop = useCallback(() => {
    stopSpeech();
    setLessonSpeakingId(null);
  }, []);

  const read = useCallback(
    async (learning: Learning, mode: "full" | "summary" = "full") => {
      if (getLessonSpeakingId() === learning.id) {
        stop();
        return;
      }
      stop();
      const lang = normalizeCrewLanguage(i18n.language);
      const chunks = buildLessonSpeechChunks(
        learning,
        { do: t("learn.do"), dont: t("learn.dont") },
        mode,
      );
      setLessonSpeakingId(learning.id);
      try {
        try {
          const wav = await getLearningSpeech(learning.id, lang, mode);
          await playGeminiAudioBlob(wav);
        } catch {
          if (!canUseSpeechSynthesis()) throw new Error("speech_unavailable");
          await speakChunks(chunks, lang);
        }
      } finally {
        if (getLessonSpeakingId() === learning.id) {
          setLessonSpeakingId(null);
        }
      }
    },
    [i18n.language, stop, t],
  );

  const isReading = useCallback((id: string) => speakingId === id, [speakingId]);

  return { read, stop, speaking: speakingId !== null, isReading, available: canUseSpeechSynthesis() };
}