import { SignIn, SignUp, UserButton, useAuth, useUser } from "@clerk/react";
import React, { useCallback, useEffect, useState } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
} from "react-router-dom";

import { ImportPage } from "./ImportPage.jsx";
import { ThemeToggle } from "./theme.jsx";

import { apiRequest } from "./api.js";
import { DossierPage, DossiersPage, TemplateEditor, TemplatesPage } from "./WorkflowPages.jsx";

function Brand({ compact = false }) {
  return (
    <Link className={`brand${compact ? " brand-compact" : ""}`} to="/">
      <span className="brand-mark" aria-hidden="true">F</span>
      {!compact && <span>formcraft</span>}
    </Link>
  );
}

function AuthPage({ mode, returnTo }) {
  const isSignIn = mode === "sign-in";
  return (
    <main className="auth-page">
      <section className="auth-panel">
        <div className="auth-toolbar"><Brand /><ThemeToggle /></div>
        <div className="auth-content">
          <span className="eyebrow">HR WORKSPACE</span>
          <h1>{isSignIn ? "Make paperwork work for you." : "Create your HR account."}</h1>
          <p className="muted">Manage form reviews and record HR responses.</p>
          <div className="clerk-auth">
            {isSignIn
              ? <SignIn routing={returnTo ? "hash" : "path"} path={returnTo ? undefined : "/sign-in"} signUpUrl="/sign-up" fallbackRedirectUrl={returnTo || "/"} signUpFallbackRedirectUrl={returnTo || "/"} />
              : <SignUp routing="path" path="/sign-up" signInUrl="/sign-in" fallbackRedirectUrl="/" />}
          </div>
        </div>
        <span className="auth-copyright">© 2026 Formcraft</span>
      </section>
      <aside className="auth-art">
        <div className="art-glow" />
        <div className="art-copy">
          <span className="art-pill"><span className="status-dot" /> DOCUMENTS, REIMAGINED</span>
          <h2>From static pages<br />to <em>smart experiences.</em></h2>
          <p>Review every generated form before using it.</p>
          <div className="paper-preview" aria-hidden="true">
            <div className="paper-header"><span className="paper-icon">F</span><span className="paper-lines"><i /><i /></span><span className="paper-dots">•••</span></div>
            <div className="paper-title" />
            <div className="paper-row"><span /><i /></div>
            <div className="paper-row"><span /><i /></div>
            <div className="paper-row paper-row-short"><span /><i /></div>
            <div className="paper-submit" />
          </div>
          <div className="art-caption"><span className="sparkle">✳</span> A better way to collect information</div>
        </div>
        <span className="art-index">01 — 03</span>
      </aside>
    </main>
  );
}

function AppShell({ children, email, roles }) {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <div className="workspace-switcher">
          <span className="workspace-avatar">{(email?.[0] || "H").toUpperCase()}</span>
          <span className="workspace-name"><strong>Workspace roles</strong><small>{roles.map((role) => ({
            requester: "Requester", template_admin: "Template admin", hr_manager: "HR manager", validator: "Validator",
          })[role]).join(", ")}</small></span>
        </div>
        <span className="nav-heading">WORKSPACE</span>
        <nav className="side-nav" aria-label="Main navigation">
          <Link className="nav-link" to="/templates"><span className="nav-icon">▦</span> Templates</Link>
          <Link className="nav-link" to="/dossiers"><span className="nav-icon">☷</span> Dossiers</Link>
          {roles.includes("template_admin") && <Link className="nav-link" to="/generate"><span className="nav-icon">＋</span> Import Word</Link>}
        </nav>
        <div className="sidebar-bottom">
          <div className="profile-button">
            <UserButton />
            <span className="profile-copy"><strong>{email}</strong><small>Manage account</small></span>
          </div>
        </div>
      </aside>
      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumb"><span>HR workspace</span><span className="breadcrumb-divider">/</span><strong>RH Flow</strong></div>
          <div className="topbar-right"><ThemeToggle /><span className="top-avatar">{(email?.[0] || "H").toUpperCase()}</span></div>
        </header>
        {children}
      </main>
    </div>
  );
}

export default function App() {
  const { getToken, isLoaded, isSignedIn } = useAuth();
  const { user } = useUser();
  const getApiToken = useCallback(async () => {
    const token = await getToken();
    if (!token) throw new Error("Your Clerk session has expired. Sign in again.");
    return token;
  }, [getToken]);
  const email = user?.primaryEmailAddress?.emailAddress || "";

  const [profile, setProfile] = useState(null);
  const [profileError, setProfileError] = useState("");

  useEffect(() => {
    let current = true;
    setProfile(null);
    setProfileError("");
    if (isSignedIn) apiRequest("/api/auth/me", { token: getApiToken }).then(
      (result) => { if (current) setProfile(result); },
      (failure) => { if (current) setProfileError(failure.message); },
    );
    return () => { current = false; };
  }, [getApiToken, isSignedIn, user?.id]);


  if (!isLoaded) {
    return <main className="auth-page"><section className="auth-panel">Loading your workspace…</section></main>;
  }

  if (isSignedIn && !profile) {
    return <main className="auth-page"><section className="auth-panel">
      <div className="auth-toolbar"><Brand /><ThemeToggle /></div>
      {profileError ? <p className="message message-error" role="alert">{profileError}</p> : <p role="status">Loading your permissions…</p>}
    </section></main>;
  }

  const roles = profile?.roles || [];
  const landing = roles.includes("validator") || roles.includes("hr_manager") ? "/dossiers" : "/templates";
  const home = isSignedIn ? landing : "/sign-in";
  const canEditTemplates = roles.includes("template_admin") || roles.includes("hr_manager");
  const workspace = (page, allowed = true) => !isSignedIn
    ? <AuthPage mode="sign-in" returnTo={window.location.pathname} />
    : allowed
    ? <AppShell email={email} roles={roles}>{page}</AppShell>
    : <Navigate to={home} replace />;

  return (
    <Routes>
      <Route path="/" element={<Navigate to={home} replace />} />
      <Route path="/sign-in/*" element={isSignedIn ? <Navigate to={home} replace /> : <AuthPage mode="sign-in" />} />
      <Route path="/sign-up/*" element={isSignedIn ? <Navigate to={home} replace /> : <AuthPage mode="sign-up" />} />
      <Route path="/templates" element={workspace(<TemplatesPage token={getApiToken} />)} />
      <Route path="/templates/:formId" element={workspace(<TemplateEditor token={getApiToken} />, canEditTemplates)} />
      <Route path="/dossiers" element={workspace(<DossiersPage token={getApiToken} />)} />
      <Route path="/dossiers/:dossierId" element={workspace(<DossierPage token={getApiToken} />)} />
      <Route path="/generate" element={workspace(<ImportPage token={getApiToken} />, roles.includes("template_admin"))} />
      <Route path="*" element={<Navigate to={home} replace />} />
    </Routes>
  );
}
