import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./locales/en";
import hi from "./locales/hi";
import { PINNED_CREW_LANGUAGE_CODES } from "@/lib/languages";

/** Full UI locales (nav, report, etc.). Other languages use English UI + localized learnings from the API. */
const UI_LOCALES = { en: { translation: en }, hi: { translation: hi } } as const;

/** Pinned fleet languages (full i18n files exist for en/hi only). */
export const LANGUAGES = PINNED_CREW_LANGUAGE_CODES.map((code) => ({ code, label: code }));

if (!i18n.isInitialized) {
  void i18n.use(initReactI18next).init({
    resources: UI_LOCALES,
    lng: "en",
    fallbackLng: "en",
    supportedLngs: false,
    nonExplicitSupportedLngs: true,
    interpolation: { escapeValue: false },
  });
}

export default i18n;