import { normalizeCrewLanguage } from "@/lib/languages";
import { learningPointLines } from "@/lib/learning-points";
import { setLessonSpeakingId, stopGeminiAudioPlayback } from "@/lib/learning-speech-store";
import type { Learning } from "@/api/types";

/** BCP-47 tags for speechSynthesis (best-effort per crew language code). */
const SPEECH_LANG: Record<string, string> = {
  en: "en-US",
  hi: "hi-IN",
  tl: "fil-PH",
  fil: "fil-PH",
  uk: "uk-UA",
  id: "id-ID",
  ar: "ar-SA",
  bn: "bn-IN",
  zh: "zh-CN",
  "zh-CN": "zh-CN",
  "zh-TW": "zh-TW",
  ja: "ja-JP",
  ko: "ko-KR",
  ru: "ru-RU",
  es: "es-ES",
  fr: "fr-FR",
  de: "de-DE",
  pt: "pt-PT",
  "pt-BR": "pt-BR",
  vi: "vi-VN",
  th: "th-TH",
  ta: "ta-IN",
  te: "te-IN",
  mr: "mr-IN",
  gu: "gu-IN",
  pa: "pa-IN",
  tr: "tr-TR",
  pl: "pl-PL",
  nl: "nl-NL",
  it: "it-IT",
};

/** Active speak generation — increment to cancel in-flight queues. */
let speakGeneration = 0;

let voicesReady: Promise<SpeechSynthesisVoice[]> | null = null;

export function speechLangForCode(code: string): string {
  const c = normalizeCrewLanguage(code);
  if (SPEECH_LANG[c]) return SPEECH_LANG[c]!;
  if (c.includes("-")) return c;
  return c;
}

export function canUseSpeechSynthesis(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
}

export function stopSpeech(): void {
  speakGeneration += 1;
  stopGeminiAudioPlayback();
  if (canUseSpeechSynthesis()) window.speechSynthesis.cancel();
}

/** Stop TTS / lesson audio and clear UI speaking state (e.g. on navigate away). */
export function stopLessonReadAloud(): void {
  stopSpeech();
  setLessonSpeakingId(null);
}

function scoreVoice(voice: SpeechSynthesisVoice, langTag: string): number {
  const want = langTag.toLowerCase();
  const lang = voice.lang.toLowerCase();
  const prefix = want.split("-")[0] ?? want;
  let score = 0;

  if (lang === want) score += 120;
  else if (lang.startsWith(`${prefix}-`) || lang === prefix) score += 80;
  else if (lang.startsWith(prefix)) score += 40;

  const name = voice.name.toLowerCase();
  if (name.includes("enhanced") || name.includes("premium") || name.includes("neural")) score += 45;
  if (name.includes("google")) score += 35;
  if (name.includes("natural")) score += 25;
  if (name.includes("siri") || name.includes("samantha") || name.includes("karen")) score += 20;
  // Local voices avoid choppy network streaming on some shipboard tablets.
  if (voice.localService) score += 15;

  if (name.includes("espeak") || name.includes("festival") || name.includes("android default")) score -= 80;
  if (name.includes("compact")) score -= 40;

  return score;
}

export function pickVoiceForLang(langTag: string, voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  if (!voices.length) return undefined;
  const ranked = [...voices].sort((a, b) => scoreVoice(b, langTag) - scoreVoice(a, langTag));
  const best = ranked[0];
  return best && scoreVoice(best, langTag) > 0 ? best : ranked[0];
}

export function getVoicesWhenReady(): Promise<SpeechSynthesisVoice[]> {
  if (!canUseSpeechSynthesis()) return Promise.resolve([]);
  if (voicesReady) return voicesReady;

  voicesReady = new Promise((resolve) => {
    const synth = window.speechSynthesis;
    const done = () => resolve(synth.getVoices());

    const existing = synth.getVoices();
    if (existing.length > 0) {
      done();
      return;
    }

    const timeout = window.setTimeout(done, 1500);
    const onVoices = () => {
      window.clearTimeout(timeout);
      synth.removeEventListener("voiceschanged", onVoices);
      done();
    };
    synth.addEventListener("voiceschanged", onVoices);
  });

  return voicesReady;
}

/** Split into short phrases — long single utterances often distort on mobile engines. */
export function splitForSpeech(text: string, maxLen = 180): string[] {
  const normalized = text.replace(/\s+/g, " ").trim();
  if (!normalized) return [];

  const sentences = normalized.split(/(?<=[.!?।])\s+/u).filter(Boolean);
  const chunks: string[] = [];

  for (const sentence of sentences) {
    if (sentence.length <= maxLen) {
      chunks.push(sentence);
      continue;
    }
    let rest = sentence;
    while (rest.length > maxLen) {
      const slice = rest.slice(0, maxLen);
      const breakAt = Math.max(slice.lastIndexOf(", "), slice.lastIndexOf(" "), 0);
      const cut = breakAt > 40 ? breakAt : maxLen;
      chunks.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    if (rest) chunks.push(rest);
  }

  return chunks;
}

export function buildLessonSpeechChunks(
  l: Learning,
  labels: { do: string; dont: string },
  mode: "full" | "summary" = "full",
): string[] {
  const chunks: string[] = [];
  if (l.title) chunks.push(l.title);
  const contextLines = learningPointLines(l.context);
  if (contextLines.length) chunks.push(...contextLines);
  if (mode === "summary") return splitForSpeech(chunks.join(". "));

  const situationLines = learningPointLines(l.situation);
  if (situationLines.length) chunks.push(...situationLines);
  for (const point of l.do_points) {
    chunks.push(`${labels.do}. ${point}`);
  }
  for (const point of l.dont_points) {
    chunks.push(`${labels.dont}. ${point}`);
  }
  if (l.check_question?.q) chunks.push(l.check_question.q);

  return chunks.flatMap((c) => splitForSpeech(c));
}

/** @deprecated use buildLessonSpeechChunks */
export function buildLessonSpeechText(
  l: Learning,
  labels: { do: string; dont: string },
  mode: "full" | "summary" = "full",
): string {
  return buildLessonSpeechChunks(l, labels, mode).join(" ");
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function speakOneChunk(
  text: string,
  langTag: string,
  voice: SpeechSynthesisVoice | undefined,
  gen: number,
): Promise<void> {
  return new Promise((resolve, reject) => {
    if (!canUseSpeechSynthesis() || gen !== speakGeneration) {
      resolve();
      return;
    }
    const synth = window.speechSynthesis;
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = langTag;
    if (voice) utter.voice = voice;
    utter.rate = 0.8;
    utter.pitch = 1;
    utter.volume = 1;

    utter.onend = () => {
      if (gen === speakGeneration) resolve();
    };
    utter.onerror = (ev) => {
      if (gen !== speakGeneration) {
        resolve();
        return;
      }
      reject(new Error(ev.error ?? "speech_failed"));
    };

    synth.speak(utter);
    // Chrome sometimes stays paused until resume() is called.
    if (synth.paused) synth.resume();
  });
}

export async function speakText(text: string, crewLangCode: string): Promise<void> {
  if (!canUseSpeechSynthesis()) {
    throw new Error("speech_unavailable");
  }

  const gen = ++speakGeneration;
  const synth = window.speechSynthesis;
  synth.cancel();
  await delay(100);

  if (gen !== speakGeneration) return;

  const voices = await getVoicesWhenReady();
  const langTag = speechLangForCode(crewLangCode);
  const voice = pickVoiceForLang(langTag, voices);
  const chunks = splitForSpeech(text);

  for (const chunk of chunks) {
    if (gen !== speakGeneration) return;
    await speakOneChunk(chunk, langTag, voice, gen);
    // Brief gap reduces clipped / warbled joins between chunks.
    if (gen === speakGeneration) await delay(120);
  }
}

export async function speakChunks(chunks: string[], crewLangCode: string): Promise<void> {
  if (!chunks.length) return;
  if (!canUseSpeechSynthesis()) throw new Error("speech_unavailable");

  const gen = ++speakGeneration;
  const synth = window.speechSynthesis;
  synth.cancel();
  await delay(100);
  if (gen !== speakGeneration) return;

  const voices = await getVoicesWhenReady();
  const langTag = speechLangForCode(crewLangCode);
  const voice = pickVoiceForLang(langTag, voices);

  for (const chunk of chunks) {
    if (gen !== speakGeneration) return;
    await speakOneChunk(chunk, langTag, voice, gen);
    if (gen === speakGeneration) await delay(120);
  }
}