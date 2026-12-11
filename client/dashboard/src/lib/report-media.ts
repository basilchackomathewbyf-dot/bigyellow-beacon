/** Split ticket attachment URLs — voice notes are not hero images. */

const AUDIO_EXT = /\.(webm|wav|mp3|ogg|m4a|aac|flac)(\?|#|$)/i;

export function isAudioMediaUrl(url: string | null | undefined): boolean {
  const u = (url || "").trim().toLowerCase();
  if (!u) return false;
  if (AUDIO_EXT.test(u)) return true;
  if (u.includes("_audio")) return true;
  return false;
}

export function isImageMediaUrl(url: string | null | undefined): boolean {
  const u = (url || "").trim();
  if (!u || isAudioMediaUrl(u)) return false;
  if (/\/uploads\//.test(u) || /\/media\//.test(u)) return true;
  return /\.(jpe?g|png|webp|gif)(\?|#|$)/i.test(u);
}

export function ticketImageUrls(urls: string[] | null | undefined): string[] {
  return (urls ?? []).filter((u) => isImageMediaUrl(u));
}