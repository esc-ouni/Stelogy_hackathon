import { ClerkProvider } from "@clerk/react";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import App from "./App.jsx";
import { SignaturePage } from "./WorkflowPages.jsx";
import { ThemeProvider, ThemeToggle, useTheme } from "./theme.jsx";
import "./styles.css";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;
const root = ReactDOM.createRoot(document.getElementById("root"));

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

function StaffApp() {
  const { dark } = useTheme();
  if (!publishableKey) {
    return (
      <main className="auth-page">
        <section className="auth-panel">
          <div className="auth-toolbar"><ThemeToggle /></div>
          <div role="alert">
            <h1>Clerk is not configured.</h1>
            <p className="muted">Set VITE_CLERK_PUBLISHABLE_KEY in the Compose environment file, then rebuild the frontend.</p>
          </div>
        </section>
      </main>
    );
  }
  return (
    <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/" appearance={dark ? darkClerkAppearance : undefined}>
      <App />
    </ClerkProvider>
  );
}

root.render(
  <React.StrictMode>
    <ThemeProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/sign" element={<SignaturePage />} />
          <Route path="*" element={<StaffApp />} />
        </Routes>
      </BrowserRouter>
    </ThemeProvider>
  </React.StrictMode>,
);
