import { ClerkProvider } from "@clerk/react";
import React, { useEffect, useState } from "react";
import App from "./App.jsx";
import Brand from "./Brand.jsx";
import { LanguagePicker, useLanguage } from "./i18n.jsx";
import { ThemeToggle, useTheme } from "./theme.jsx";
import "./staff.css";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;
const clerkLanguages = {
  en: () => import("@clerk/localizations/en-US").then((module) => module.enUS),
  fr: () => import("@clerk/localizations/fr-FR").then((module) => module.frFR),
};

const darkClerkAppearance = {
  variables: {
    colorPrimary: "#b9aaff",
    colorPrimaryForeground: "#1d1634",
    colorBackground: "#1b1929",
    colorForeground: "#f1effb",
    colorMuted: "#242137",
    colorMutedForeground: "#b6b0ca",
    colorNeutral: "#f1effb",
    colorInput: "#141221",
    colorInputForeground: "#f1effb",
    colorBorder: "#3d3753",
    colorDanger: "#ffadb7",
  },
};

export default function StaffApp() {
  const { language, t } = useLanguage();
  const { dark } = useTheme();
  const [clerkLocale, setClerkLocale] = useState(null);
  useEffect(() => {
    if (!publishableKey || (language === "en" && !clerkLocale) || clerkLocale?.language === language) return;
    let active = true;
    clerkLanguages[language]().then((strings) => {
      if (active) setClerkLocale({ language, strings });
    }).catch((error) => console.error("Could not load Clerk translations.", error));
    return () => { active = false; };
  }, [language, clerkLocale]);
  if (!publishableKey) {
    return (
      <main className="auth-page">
        <section className="auth-panel">
          <div className="auth-toolbar"><Brand /><div className="appearance-controls"><LanguagePicker /><ThemeToggle /></div></div>
          <div role="alert">
            <h1>{t("Clerk is not configured.")}</h1>
            <p className="muted">{t("Set VITE_CLERK_PUBLISHABLE_KEY in the Compose environment file, then rebuild the frontend.")}</p>
          </div>
        </section>
      </main>
    );
  }
  return (
    <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/"
      localization={clerkLocale?.strings} appearance={dark ? darkClerkAppearance : undefined}>
      <App />
    </ClerkProvider>
  );
}
