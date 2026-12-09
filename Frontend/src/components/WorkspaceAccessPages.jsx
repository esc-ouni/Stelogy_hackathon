import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Spinner from "./Spinner.jsx";
import ApprovalSteps from "./ApprovalSteps.jsx";
import FormInvitations from "./FormInvitations.jsx";
import { reviewLabels } from "./SubmissionReviewsPage.jsx";

function useWorkspaceData(path, token, request) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    request(path, { token })
      .then((result) => { if (active) setData(result); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [path, token, request]);

  return { data, setData, error, setError };
}

export function AdminAccountsPage({ token, request }) {
  const { data: accounts, setData, error, setError } = useWorkspaceData("/api/admin/hr-accounts", token, request);
  const [busy, setBusy] = useState(false);

  async function updateAccount(id, action, method, values) {
    setBusy(true);
    setError("");
    try {
      const updated = await request(`/api/admin/hr-accounts/${id}/${action}`, {
        token, method, body: JSON.stringify(values),
      });
      setData((current) => current.map((account) => account.id === id ? updated : account));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-content">
      <div className="form-detail-heading"><div><h1>Workspace accounts</h1><p className="muted">Assign a role and approve access after the user signs in with a verified email.</p></div></div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {!accounts && !error && <Spinner label="Loading accounts…" />}
      {accounts && (accounts.length ? (
        <div className="form-list">
          {accounts.map((account) => (
            <article key={account.id} className="form-list-item workspace-list-item">
              <span className="form-list-copy"><strong>{account.email}</strong><small>Joined {new Date(account.created_at).toLocaleDateString()}</small></span>
              <span className={`status-pill ${account.access_status}`}>{account.access_status === "pending" ? "Awaiting approval" : account.access_status === "approved" ? "Approved" : "Declined"}</span>
              <select aria-label={`Role for ${account.email}`} className="workspace-role-select" value={account.role} disabled={busy || account.access_status === "rejected"} onChange={(event) => updateAccount(account.id, "role", "PUT", { role: event.target.value })}>
                <option value="hr">HR</option>
                <option value="af">Administratif et Financier (AF)</option>
              </select>
              {account.access_status === "pending" && <div className="workspace-list-actions">
                <button className="button button-outline" disabled={busy} onClick={() => updateAccount(account.id, "decision", "POST", { decision: "rejected" })}>Decline</button>
                <button className="button button-primary" disabled={busy} onClick={() => updateAccount(account.id, "decision", "POST", { decision: "approved" })}>Approve</button>
              </div>}
            </article>
          ))}
        </div>
      ) : <div className="empty-state compact-empty"><strong>No workspace accounts yet</strong></div>)}
    </div>
  );
}

export function CopyPublishedFormLink({ url }) {
  const [copied, setCopied] = useState(false);
  const [showUrl, setShowUrl] = useState(false);
  const absoluteUrl = new URL(url, window.location.origin).href;

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(absoluteUrl);
      setCopied(true);
      setShowUrl(false);
    } catch {
      setCopied(false);
      setShowUrl(true);
    }
  }

  return (
    <>
      <button className="button button-outline" type="button" onClick={copyLink}>{copied ? "Copied" : "Copy workspace link"}</button>
      {showUrl && <label className="workspace-copy-link">Copy this workspace link <input readOnly value={absoluteUrl} onFocus={(event) => event.target.select()} /></label>}
    </>
  );
}

export function ValidFormsPage({ token, request }) {
  const { data: forms, error } = useWorkspaceData("/api/validforms", token, request);

  return (
    <div className="page-content">
      <div className="form-detail-heading"><div><h1>Valid forms</h1><p className="muted">Published forms for approved HR accounts and administrators.</p></div></div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {!forms && !error && <Spinner label="Loading published forms…" />}
      {forms && (forms.length ? (
        <div className="form-list">
          {forms.map((form) => (
            <article key={form.id} className="form-list-item workspace-list-item">
              <span className="form-list-copy"><strong>{form.title}</strong><small>Version {form.version}</small></span>
              <div className="workspace-list-actions">
                <Link className="button button-primary" to={form.url}>Open form</Link>
                <CopyPublishedFormLink url={form.url} />
              </div>
            </article>
          ))}
        </div>
      ) : <div className="empty-state compact-empty"><strong>No published forms yet</strong></div>)}
    </div>
  );
}

export function PublishedFormPage({ token, request, FormEntry, canSendInvitations }) {
  const { formId } = useParams();
  return <PublishedForm key={formId} formId={formId} token={token} request={request} FormEntry={FormEntry} canSendInvitations={canSendInvitations} />;
}

function PublishedForm({ formId, token, request, FormEntry, canSendInvitations }) {
  const { data: form, error } = useWorkspaceData(`/api/validforms/${formId}`, token, request);
  const [submitted, setSubmitted] = useState(null);

  async function submit(payload) {
    setSubmitted(await request(form.submission_url, { token, method: "POST", body: JSON.stringify(payload) }));
  }

  return (
    <div className="page-content">
      <Link to="/validforms" className="back-link">← Valid forms</Link>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {!form && !error && <Spinner label="Loading form…" />}
      {form && (
        <>
          <div className="form-detail-heading"><div><span className="eyebrow">VERSION {form.version}</span><h1>{form.title}</h1><p className="muted">{form.description}</p></div></div>
          {submitted ? (
            <div className="message message-info" role="status">
              <div>{submitted.review ? "Your response is awaiting review." : "Your response has been saved."} <Link to="/my-submissions">View my responses</Link></div>
              <ApprovalSteps review={submitted.review} />
            </div>
          ) : <section className="upload-card"><FormEntry fields={form.fields} onSubmit={submit} submitLabel="Submit response" /></section>}
          {canSendInvitations && <FormInvitations path={form.invitations_url} token={token} request={request} canSend />}
        </>
      )}
    </div>
  );
}

export function MySubmissionsPage({ token, request }) {
  const { data: submissions, error } = useWorkspaceData("/api/my-submissions", token, request);
  return (
    <div className="page-content">
      <div className="form-detail-heading"><h1>My responses</h1></div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {!submissions && !error && <Spinner label="Loading responses…" />}
      {submissions && (submissions.length ? (
        <div className="form-list">
          {submissions.map((submission) => (
            <article key={submission.id} className="form-list-item workspace-list-item">
              <span className="form-list-copy"><strong>{submission.form_title}</strong><small>Version {submission.form_version} · {new Date(submission.submitted_at).toLocaleString()}</small></span>
              <div className="review-table-status">
                <span className={`status-pill ${submission.review?.status || "submitted"}`}>{submission.review ? reviewLabels[submission.review.status] : "Submitted"}</span>
                <ApprovalSteps review={submission.review} />
              </div>
            </article>
          ))}
        </div>
      ) : <div className="empty-state compact-empty"><strong>No responses submitted yet</strong></div>)}
    </div>
  );
}
