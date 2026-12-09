import { LanguagePicker, useLanguage } from "./i18n.jsx";
import { SignIn, SignUp, UserButton, useAuth, useUser } from "@clerk/react";
import React, { lazy, Suspense, useCallback } from "react";
import {
  NavLink,
  Navigate,
  Route,
  Routes,
} from "react-router-dom";

import { ThemeToggle } from "./theme.jsx";
import Brand from "./Brand.jsx";
import { roleLabels } from "./roles.js";
import { useRecord } from "./useRecord.js";
import ImportNotifications, { ImportNotificationProvider } from "./ImportNotifications.jsx";

const TemplatesPage = lazy(() => import("./TemplatesPage.jsx"));
const DossiersPage = lazy(() => import("./DossiersPage.jsx"));
const ImportPage = lazy(() => import("./ImportPage.jsx"));
const DossierPage = lazy(() => import("./DossierPage.jsx"));
const TemplateEditor = lazy(() => import("./TemplateEditor.jsx"));
const AccountPage = lazy(() => import("./AccountPage.jsx"));

function AuthPage({ mode, returnTo }) {
  const { t } = useLanguage();
  const isSignIn = mode === "sign-in";
  return (
    <main className="auth-page">
      <section className="auth-panel">
        <div className="auth-toolbar"><Brand /><div className="appearance-controls"><LanguagePicker /><ThemeToggle /></div></div>
        <div className="auth-content">
          <span className="eyebrow">{t("HR WORKSPACE")}</span>
          <h1>{t(isSignIn ? "Make paperwork work for you." : "Create your HR account.")}</h1>
          <p className="muted">{t("Manage form reviews and record HR responses.")}</p>
          <div className="clerk-auth">
            {isSignIn
              ? <SignIn routing={returnTo ? "hash" : "path"} path={returnTo ? undefined : "/sign-in"} signUpUrl="/sign-up" fallbackRedirectUrl={returnTo || "/"} signUpFallbackRedirectUrl={returnTo || "/"} />
              : <SignUp routing="path" path="/sign-up" signInUrl="/sign-in" fallbackRedirectUrl="/" />}
          </div>
        </div>
        <span className="auth-copyright">© 2026 RH Flow</span>
      </section>
      <aside className="auth-art">
        <div className="art-glow" />
        <div className="art-copy">
          <h2>{t("From static pages")}<br /><em>{t("to smart experiences.")}</em></h2>
          <p>{t("Review every generated form before using it.")}</p>
          <div className="paper-preview" aria-hidden="true">
            <div className="paper-header"><span className="paper-icon">RH</span><span className="paper-lines"><i /><i /></span><span className="paper-dots">•••</span></div>
            <div className="paper-title" />
            <div className="paper-row"><span /><i /></div>
            <div className="paper-row"><span /><i /></div>
            <div className="paper-row paper-row-short"><span /><i /></div>
            <div className="paper-submit" />
          </div>
        </div>
      </aside>
    </main>
  );
}

function AppShell({ children, profile, name }) {
  const { t } = useLanguage();
  const { email, roles } = profile;
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand home />
        <span className="nav-heading">{t("WORKSPACE")}</span>
        <nav className="side-nav" aria-label={t("Main navigation")}>
          <NavLink className="nav-link" to="/templates" aria-label={t("Templates")} title={t("Templates")}><span className="nav-icon" aria-hidden="true">▦</span> {t("Templates")}</NavLink>
          {(roles.includes("template_admin") || roles.includes("hr_manager")) && <NavLink className="nav-link" to="/approvals" aria-label={t("Approvals")} title={t("Approvals")}><span className="nav-icon" aria-hidden="true">✓</span> {t("Approvals")}</NavLink>}
          <NavLink className="nav-link" to="/dossiers" aria-label={t("Dossiers")} title={t("Dossiers")}><span className="nav-icon" aria-hidden="true">☷</span> {t("Dossiers")}</NavLink>
          {roles.includes("template_admin") && <NavLink className="nav-link" to="/generate" aria-label={t("Import Word")} title={t("Import Word")}><span className="nav-icon" aria-hidden="true">＋</span> {t("Import Word")}</NavLink>}
          <NavLink className="nav-link" to="/account" aria-label={t("Your account")} title={t("Your account")}><span className="nav-icon" aria-hidden="true">◎</span> {t("Your account")}</NavLink>
        </nav>
        <div className="sidebar-bottom">
          <UserButton />
        </div>
      </aside>
      <main className="main-panel">
        <header className="topbar">
          <div className="topbar-brand"><Brand home /></div>
          <div className="workspace-identity">
            <strong title={email}>{name || email}</strong>
            <ul className="role-badges" aria-label={t("Your roles")}>
              {roles.map((role) => <li className="role-badge" key={role}>{t(roleLabels[role] || role)}</li>)}
            </ul>
          </div>
          <div className="appearance-controls">
            {roles.includes("template_admin") && <ImportNotifications />}
            <LanguagePicker /><ThemeToggle />
          </div>
        </header>
        <Suspense fallback={<p className="page-content muted" role="status">{t("Loading page…")}</p>}>{children}</Suspense>
      </main>
    </div>
  );
}

export default function App() {
  const { t } = useLanguage();
  const { getToken, isLoaded, isSignedIn, sessionId } = useAuth();
  const { user } = useUser();
  const getApiToken = useCallback(async () => {
    if (!sessionId) throw new Error("Your Clerk session has expired. Sign in again.");
    const token = await getToken();
    if (!token) throw new Error("Your Clerk session has expired. Sign in again.");
    return token;
  }, [getToken, sessionId]);
  const { record: profile, error: profileError, reload } = useRecord(isSignedIn ? "/api/auth/me" : null, getApiToken);

  if (!isLoaded) {
    return <main className="auth-page"><section className="auth-panel">{t("Loading your workspace…")}</section></main>;
  }

  if (isSignedIn && !profile) {
    return <main className="auth-page"><section className="auth-panel">
      <div className="auth-toolbar"><Brand /><div className="appearance-controls"><LanguagePicker /><ThemeToggle /></div></div>
      {profileError ? <>
        <p className="message message-error" role="alert">{t(profileError)}</p>
        <button className="button button-outline" onClick={reload}>{t("Try again")}</button>
      </> : <p role="status">{t("Loading your permissions…")}</p>}
    </section></main>;
  }

  const roles = profile?.roles || [];
  const name = user?.fullName?.trim();
  const landing = roles.includes("validator") || roles.includes("hr_manager") ? "/dossiers" : "/templates";
  const home = isSignedIn ? landing : "/sign-in";
  const canEditTemplates = roles.includes("template_admin") || roles.includes("hr_manager");
  const workspace = (page, allowed = true) => !isSignedIn
    ? <AuthPage mode="sign-in" returnTo={window.location.pathname} />
    : allowed
    ? <AppShell profile={profile} name={name}>{page}</AppShell>
    : <Navigate to={home} replace />;

  return (
    <ImportNotificationProvider key={sessionId} enabled={roles.includes("template_admin")} token={getApiToken}>
      <Routes>
        <Route path="/" element={<Navigate to={home} replace />} />
        <Route path="/sign-in/*" element={isSignedIn ? <Navigate to={home} replace /> : <AuthPage mode="sign-in" />} />
        <Route path="/sign-up/*" element={isSignedIn ? <Navigate to={home} replace /> : <AuthPage mode="sign-up" />} />
        <Route path="/templates" element={workspace(<TemplatesPage token={getApiToken} />)} />
        <Route path="/approvals" element={workspace(<TemplatesPage token={getApiToken} draftsOnly />, canEditTemplates)} />
        <Route path="/templates/:formId" element={workspace(<TemplateEditor token={getApiToken} />, canEditTemplates)} />
        <Route path="/dossiers" element={workspace(<DossiersPage token={getApiToken} />)} />
        <Route path="/dossiers/:dossierId" element={workspace(<DossierPage token={getApiToken} />)} />
        <Route path="/account" element={workspace(<AccountPage profile={profile} name={name} />)} />
        <Route path="/generate" element={workspace(<ImportPage token={getApiToken} />, roles.includes("template_admin"))} />
        <Route path="*" element={<Navigate to={home} replace />} />
      </Routes>
    </ImportNotificationProvider>
  );
}
