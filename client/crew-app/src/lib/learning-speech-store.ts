import { useSyncExternalStore } from "react";

let speakingId: string | null = null;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

let currentAudio: HTMLAudioElement | null = null;

export function setLessonSpeakingId(id: string | null) {
  speakingId = id;
  emit();
}

export function stopGeminiAudioPlayback(): void {
  if (currentAudio) {
    currentAudio.pause();
    if (currentAudio.src.startsWith("blob:")) {
      URL.revokeObjectURL(currentAudio.src);
    }
    currentAudio = null;
  }
}

export function playGeminiAudioBlob(blob: Blob): Promise<void> {
  stopGeminiAudioPlayback();
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio.playbackRate = 0.8;
    audio.preservesPitch = true;
    currentAudio = audio;
    audio.onended = () => {
      URL.revokeObjectURL(url);
      if (currentAudio === audio) currentAudio = null;
      resolve();
    };
    audio.onerror = () => {
      URL.revokeObjectURL(url);
      if (currentAudio === audio) currentAudio = null;
      reject(new Error("audio_playback_failed"));
    };
    void audio.play().catch(reject);
  });
}

export function getLessonSpeakingId(): string | null {
  return speakingId;
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useLessonSpeakingId() {
  return useSyncExternalStore(subscribe, getLessonSpeakingId, () => null);
}