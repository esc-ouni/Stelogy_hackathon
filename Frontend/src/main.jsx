import { ClerkProvider } from "@clerk/react";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import App, { EmailFormInvitationPage } from "./App.jsx";
import "./styles.css";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;
const root = ReactDOM.createRoot(document.getElementById("root"));

function StaffApp() {
  if (!publishableKey) {
    return (
      <main className="auth-page">
        <section className="auth-panel" role="alert">
          <h1>Clerk is not configured.</h1>
          <p className="muted">Set VITE_CLERK_PUBLISHABLE_KEY in the Compose environment file, then rebuild the frontend.</p>
        </section>
      </main>
    );
  }
  return (
    <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/">
      <App />
    </ClerkProvider>
  );
}

root.render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/respond/:token" element={<EmailFormInvitationPage />} />
        <Route path="*" element={<StaffApp />} />
      </Routes>
    </BrowserRouter>
  </React.StrictMode>,
);
