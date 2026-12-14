import { formatDistanceToNowStrict, format } from "date-fns";

/** Shore stores UTC. A timestamp without a zone is UTC, not the browser's zone. */
export function parseUtc(iso: string): Date {
  if (!iso) return new Date(NaN);
  let value = iso.trim();
  if (value.includes(" ") && !value.includes("T")) value = value.replace(" ", "T");
  if (!/[zZ]$/.test(value) && !/[+-]\d{2}:\d{2}$/.test(value)) value += "Z";
  return new Date(value);
}

export const relTime = (iso: string) => {
  const date = parseUtc(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return formatDistanceToNowStrict(date, { addSuffix: true });
};
export const dateTime = (iso: string) => {
  const date = parseUtc(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return format(date, "d MMM, HH:mm");
};
export const shortDate = (iso: string) => {
  const date = parseUtc(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return format(date, "d MMM yyyy");
};
export const bytes = (n: number) => (n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.round(n / 1024)} KB`);
export const pct = (n: number) => `${Math.round(n * 100)}%`;
