import { useLanguage } from "./i18n.jsx";
import React, { createContext, useContext, useEffect, useLayoutEffect, useState } from "react";

const ThemeContext = createContext(null);
const themeKey = "formcraft-theme";
const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");

function readPreference() {
  try {
    const saved = window.localStorage.getItem(themeKey);
    return saved === "light" || saved === "dark" ? saved : null;
  } catch {
    return null;
  }
}

export function ThemeProvider({ children }) {
  const [preference, setPreference] = useState(readPreference);
  const [systemDark, setSystemDark] = useState(() => systemTheme.matches);
  const dark = preference ? preference === "dark" : systemDark;

  useEffect(() => {
    const updateSystemTheme = () => setSystemDark(systemTheme.matches);
    systemTheme.addEventListener("change", updateSystemTheme);
    updateSystemTheme();
    return () => systemTheme.removeEventListener("change", updateSystemTheme);
  }, []);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }, [dark]);

  function toggleTheme() {
    const next = dark ? "light" : "dark";
    setPreference(next);
    try {
      window.localStorage.setItem(themeKey, next);
    } catch {
      // The current page can still switch themes when storage is unavailable.
    }
  }

  return <ThemeContext.Provider value={{ dark, toggleTheme }}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  return useContext(ThemeContext);
}

export function ThemeToggle() {
  const { t } = useLanguage();
  const { dark, toggleTheme } = useTheme();
  return (
    <button className="theme-toggle" type="button" aria-label={t("Dark mode")} aria-pressed={dark} onClick={toggleTheme}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        {dark ? (
          <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4" /></>
        ) : (
          <path d="M20.9 13.35A9 9 0 0 1 10.65 3.1a9 9 0 1 0 10.25 10.25Z" />
        )}
      </svg>
    </button>
  );
}
