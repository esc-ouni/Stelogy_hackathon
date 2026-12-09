import React, { createContext, useContext, useLayoutEffect, useMemo, useState } from "react";
import french from "./messages.fr.js";

const LocaleContext = createContext(null);
const STORAGE_KEY = "rhflow-language";
const locales = { en: "en-US", fr: "fr-FR" };
const supported = (language) => language === "en" || language === "fr";

export function translate(language, message, values = {}) {
  if (typeof message !== "string") return message ?? "";
  const pattern = language === "fr" && Object.hasOwn(french, message) ? french[message] : message;
  return pattern.replace(/\{(\w+)\}/g, (original, key) => (Object.hasOwn(values, key) ? values[key] : original));
}

function initialLanguage() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (supported(saved)) return saved;
  } catch {
    // The browser locale is available even when storage is disabled.
  }
  const linkLanguage = new URLSearchParams(window.location.search).get("lang");
  if (supported(linkLanguage)) return linkLanguage;
  return navigator.language?.toLowerCase().startsWith("fr") ? "fr" : "en";
}

export function LanguageProvider({ children }) {
  const [language, setLanguage] = useState(initialLanguage);

  useLayoutEffect(() => {
    document.documentElement.lang = language;
    document.title = translate(language, "RH Flow — HR forms and approvals");
  }, [language]);

  const context = useMemo(() => ({
    language,
    t: (message, values) => translate(language, message, values),
    date: (value, options) => new Date(value).toLocaleString(locales[language], options),
    setLanguage(next) {
      setLanguage(next);
      try {
        window.localStorage.setItem(STORAGE_KEY, next);
      } catch {
        // The current page retains the selected language without storage.
      }
    },
  }), [language]);

  return <LocaleContext.Provider value={context}>{children}</LocaleContext.Provider>;
}

export function useLanguage() {
  return useContext(LocaleContext);
}

export function LanguagePicker() {
  const { language, t, setLanguage } = useLanguage();
  return <select className="language-picker" aria-label={t("Language")} value={language}
    onChange={(event) => setLanguage(event.target.value)}>
    <option value="en" lang="en">English</option>
    <option value="fr" lang="fr">Français</option>
  </select>;
}
