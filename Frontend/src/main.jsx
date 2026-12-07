import { ClerkProvider } from "@clerk/react";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App.jsx";
import "./styles.css";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;
const root = ReactDOM.createRoot(document.getElementById("root"));

if (!publishableKey) {
  root.render(
    <main className="auth-page">
      <section className="auth-panel" role="alert">
        <h1>Clerk is not configured.</h1>
        <p className="muted">Set VITE_CLERK_PUBLISHABLE_KEY in Frontend/.env, then restart Vite or rebuild the frontend.</p>
      </section>
    </main>,
  );
} else {
  root.render(
    <React.StrictMode>
      <BrowserRouter>
        <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/">
          <App />
        </ClerkProvider>
      </BrowserRouter>
    </React.StrictMode>,
  );
}
