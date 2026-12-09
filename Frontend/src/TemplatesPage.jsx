import { useLanguage } from "./i18n.jsx";
import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiRequest } from "./api.js";
import { usePagedRecords } from "./usePagedRecords.js";
import ListPagination from "./ListPagination.jsx";
import { useLatestImport } from "./ImportNotifications.jsx";
import { Action, Feedback, Input } from "./workflow.jsx";

function InviteRequester({ formId, token }) {
  const { t } = useLanguage();
  const [opened, setOpened] = useState(false);
  return <details className="request-invitation" onToggle={(event) => {
    if (event.currentTarget.open) setOpened(true);
  }}>
    <summary className="button button-outline">{t("Send form by email")}</summary>
    {opened && <InvitationForm formId={formId} token={token} />}
  </details>;
}

function InvitationForm({ formId, token }) {
  const { t } = useLanguage();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function invite(event) {
    event.preventDefault();
    setBusy(true);
    setSent(false);
    setError("");
    try {
      const result = await apiRequest(`/api/templates/${formId}/invite`, {
        token, method: "POST", body: JSON.stringify({ email }),
      });
      if (result.sent) {
        setSent(true);
      } else {
        setError("The draft is ready, but the email could not be sent. Try again in a minute to reuse this draft.");
      }
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <form className="workflow-stack" onSubmit={invite}>
    <Input label={t("Recipient email")} type="email" autoComplete="email" required disabled={busy} value={email}
      onChange={(event) => { setEmail(event.target.value); setSent(false); setError(""); }} />
    <button className="button button-primary" disabled={busy || !email} type="submit">{t(busy ? "Sending…" : "Send invitation")}</button>
    {sent && <p role="status">{t("Invitation sent to {email}.", { email })}</p>}
    <Feedback error={error} />
  </form>;
}

export default function TemplatesPage({ token, draftsOnly = false }) {
  const { t } = useLanguage();
  const latestImport = useLatestImport();
  const path = draftsOnly ? "/api/templates?drafts=true" : "/api/templates";
  const page = usePagedRecords(path, token, undefined, latestImport);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  async function create(formId) {
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest("/api/dossiers", { token, method: "POST", body: JSON.stringify({ form_id: formId }) });
      navigate(`/dossiers/${result.id}`);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="page-content workflow-page">
    <h1>{t(draftsOnly ? "Drafts awaiting approval" : "Templates")}</h1>
    <Feedback error={error} />
    {!page.records && page.loading && <p className="muted" role="status">{t("Loading templates…")}</p>}
    {page.records?.length === 0 && <p className="muted">{t(draftsOnly ? "No drafts are awaiting approval." : "No templates are available.")}</p>}
    <div className="form-list">{page.records?.map((form) => <article className="form-list-item" key={form.id}>
      <div className="form-list-copy"><strong>{form.title}</strong><small>{t(form.status === "approved" ? "Published" : "Draft")}{form.version ? ` · ${t("Version {number}", { number: form.version })}` : ""}</small></div>
      {form.can_edit && <Link className="button button-outline" to={`/templates/${form.id}`}>{t(draftsOnly ? "Review draft" : "Open template")}</Link>}
      {form.can_request && <Action primary disabled={busy} onClick={() => create(form.id)}>{t("Start request")}</Action>}
      {form.can_edit && form.can_request && <InviteRequester formId={form.id} token={token} />}
    </article>)}</div>
    <ListPagination page={page} />
  </div>;
}
