import { LanguagePicker, useLanguage } from "./i18n.jsx";
import React, { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import Brand from "./Brand.jsx";
import { apiRequest } from "./api.js";
import { ThemeToggle } from "./theme.jsx";
import { useRecord } from "./useRecord.js";
import { Action, Feedback, Input } from "./workflow.jsx";

function EmailCodeForm({ path, token, onVerified }) {
  const { t } = useLanguage();
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!cooldown) return;
    const timer = setTimeout(() => setCooldown(0), cooldown * 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  async function sendCode() {
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest(`${path}/code`, { token, method: "POST" });
      setSent(true);
      setCode("");
      setCooldown(result.retry_after);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function verify(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest(`${path}/verify`, { token, method: "POST", body: JSON.stringify({ code }) });
      onVerified();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <form className="workflow-stack" onSubmit={verify}>
    <h1>{t("Verify your email")}</h1>
    <p>{t(sent ? "Check your inbox for the six-digit code. It expires in 10 minutes."
      : "Request a code at the address this invitation was sent to, or enter the code you already received.")}</p>
    <Feedback error={error} />
    <Input label={t("Verification code")} autoComplete="one-time-code" inputMode="numeric"
      pattern="[0-9]{6}" maxLength={6} value={code} required
      onChange={(event) => setCode(event.target.value.replace(/[^0-9]/g, ""))} />
    <div className="workflow-actions">
      <button className="button button-primary" disabled={busy || code.length !== 6} type="submit">{t("Verify code")}</button>
      <Action disabled={busy || Boolean(cooldown)} onClick={sendCode}>{t(sent ? "Send a new code" : "Send email code")}</Action>
    </div>
    {cooldown > 0 && <small className="muted">{t("You can resend after one minute.")}</small>}
  </form>;
}

function InvitationAccess({ path, token, children }) {
  const { t } = useLanguage();
  const { record, error, errorStatus, setRecord, reload } = useRecord(token ? path : null, token);
  const [done, setDone] = useState("");

  function finish(message) {
    setDone(message);
    window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}`);
  }

  return <main className="public-form-page workflow-page">
    <div className="public-form-header"><Brand /><div className="appearance-controls"><LanguagePicker /><ThemeToggle /></div></div>
    <section className="upload-card workflow-stack">
      {done ? <p role="status">{t(done)}</p>
        : record ? children({ record, token, setRecord, finish })
        : errorStatus === 401 ? <EmailCodeForm path={path} token={token} onVerified={reload} />
        : error || !token ? <Feedback error={error || "Open your personal invitation from your email."} />
        : <p role="status">{t("Opening invitation…")}</p>}
    </section>
  </main>;
}

export default function EmailAccess({ path, children }) {
  const { hash } = useLocation();
  return <InvitationAccess key={hash} path={path} token={hash.slice(1)}>{children}</InvitationAccess>;
}
