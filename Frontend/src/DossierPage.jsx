import { useLanguage } from "./i18n.jsx";
import React, { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiRequest, downloadFile } from "./api.js";
import AnswersForm from "./AnswersForm.jsx";
import { useRecord } from "./useRecord.js";
import { Action, AnswerSummary, Feedback, Input, statusLabels } from "./workflow.jsx";

const notificationMessages = {
  validation: {
    pending: "Waiting for the reviewer notification to be sent.",
    sent: "The assigned reviewer was emailed.",
    failed: "The email to the assigned reviewer failed. The dossier is still awaiting review.",
  },
  signature: {
    pending: "Waiting for the active signer's invitation to be sent.",
    sent: "The active signer was emailed a personal link.",
    failed: "The email to the active signer failed. The signature step is still pending.",
    expired: "The active signer's link expired. An authorized reviewer or HR manager can send a new one.",
  },
};

export default function DossierPage({ token }) {
  const { dossierId } = useParams();
  return <DossierDetail key={dossierId} dossierId={dossierId} token={token} />;
}

function DossierDetail({ dossierId, token }) {
  const { t, date } = useLanguage();
  const path = `/api/dossiers/${dossierId}`;
  const { record, setRecord, error, setError } = useRecord(path, token);
  const [busy, setBusy] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [notice, setNotice] = useState("");

  async function perform(task, onSuccess = async () => setRecord(await apiRequest(path, { token }))) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
      await onSuccess();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  function save(responses, submit) {
    const request = () => apiRequest(submit ? `${path}/submit` : path, {
      token, method: submit ? "POST" : "PUT", body: JSON.stringify({ responses }),
    });
    if (submit) return perform(request);
    return perform(request, () => {
      setRecord((current) => ({ ...current, responses }));
      setNotice("Draft saved.");
    });
  }

  function upload(file, fieldName) {
    const body = new FormData();
    body.append("file", file);
    const query = fieldName ? `?field_name=${encodeURIComponent(fieldName)}` : "";
    return perform(() => apiRequest(`${path}/attachments${query}`, { token, method: "POST", body }));
  }

  function action(name, payload) {
    return perform(() => apiRequest(`${path}/${name}`, { token, method: "POST", body: payload ? JSON.stringify(payload) : undefined }));
  }

  async function exportPdf() {
    setError("");
    setDownloading(true);
    try {
      await downloadFile(`${path}/pdf`, token, `dossier-${record.id.slice(0, 8)}.pdf`);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setDownloading(false);
    }
  }

  return <div className="page-content workflow-page">
    <Link className="back-link" to="/dossiers">{t("← Dossiers")}</Link>
    <Feedback error={error} focus />
    {!record && !error && <p className="muted" role="status">{t("Loading dossier…")}</p>}
    {record && <>
      <h1>{record.title}</h1>
      <p className="muted">{t(statusLabels[record.state])} · {t("Version {number}", { number: record.version })}</p>
      {busy && <p className="muted" role="status">{t("Working…")}</p>}
      {notice && <p className="message message-info" role="status">{t(notice)}</p>}
      <section className="upload-card workflow-stack">
        <h2>{t(record.snapshot ? "Locked responses" : "Responses")}</h2>
        {record.description && <p>{record.description}</p>}
        {record.snapshot && <>
          <p>{t("Approved by {name}", { name: record.snapshot.validator_name || record.snapshot.validated_by })}
            {record.snapshot.validated_at && ` · ${date(record.snapshot.validated_at)}`}</p>
          <details className="dossier-fingerprint"><summary>{t("Document fingerprint")}</summary><code>{record.digest}</code></details>
        </>}
        {record.can_edit ? <AnswersForm key={record.id} fields={record.fields} initial={record.responses} onUpload={upload} busy={busy} onSave={(answers) => save(answers, false)} onSubmit={(answers) => save(answers, true)} /> : <AnswerSummary document={record.snapshot || record} />}
      </section>
      {record.notification && <section className="upload-card workflow-stack" aria-label={t("Notification status")}>
        <h2>{t(record.notification.kind === "signature" ? "Signature invitation" : "Reviewer notification")}</h2>
        <p role="status">{t(notificationMessages[record.notification.kind][record.notification.status])}</p>
        {record.notification.expires_at && record.notification.status !== "expired" && <small className="muted">
          {t("Link expires {date}", { date: date(record.notification.expires_at) })}
        </small>}
      </section>}
      {(record.attachments.length > 0 || (record.can_edit && record.allow_attachments)) && <section className="upload-card workflow-stack">
        <h2>{t("Attachments")}</h2>
        {record.attachments.map((file) => <div className="workflow-actions" key={file.id}>
          <Action disabled={busy} onClick={() => downloadFile(`${path}/attachments/${file.id}`, token, file.filename).catch((failure) => setError(failure.message))}>{record.fields.find((field) => field.name === file.field_name)?.label} {file.filename}</Action>
          {record.can_edit && <Action disabled={busy} onClick={() => perform(() => apiRequest(`${path}/attachments/${file.id}`, { token, method: "DELETE" }))}>{t("Remove")}</Action>}
        </div>)}
        {record.can_edit && record.allow_attachments && <Input label={t("Add a PDF attachment (up to 5 MB)")} type="file" accept=".pdf,application/pdf" disabled={busy} onChange={(event) => {
          const file = event.target.files[0];
          if (!file) return;
          upload(file);
          event.target.value = "";
        }} />}
      </section>}
      {(record.can_review || record.can_resend || record.can_cancel) && <section className="upload-card workflow-stack">
        <h2>{t("Actions")}</h2>
        <div className="workflow-actions">
          {record.can_review && <>
            <Action primary disabled={busy} onClick={() => action("validate", { action: "approve" })}>{t("Approve and start signatures")}</Action>
            <Action disabled={busy} onClick={() => action("validate", { action: "refuse" })}>{t("Refuse validation")}</Action>
          </>}
          {record.can_resend && <Action disabled={busy} onClick={() => action("resend")}>
            {t(record.notification?.kind === "signature" ? "Send new signature link" : "Resend reviewer notification")}
          </Action>}
          {record.can_cancel && <Action disabled={busy} onClick={() => action("cancel")}>{t("Cancel dossier")}</Action>}
        </div>
      </section>}
      {record.state === "completed" && <section className="upload-card workflow-stack">
        <h2>{t("Final document")}</h2>
        <Action primary disabled={downloading} onClick={exportPdf}>{t(downloading ? "Preparing PDF…" : "Download signed PDF")}</Action>
      </section>}
      {record.steps.length > 0 && <section className="upload-card workflow-stack">
        <h2>{t("Signature steps")}</h2>
        <ol>{record.steps.map((step, index) => <li key={index}>{t(step.role)} · {step.name} · {t(step.decision || (index === record.active_step ? "Active" : "Pending"))}{step.decided_at && ` · ${date(step.decided_at)}`}</li>)}</ol>
      </section>}
      {record.history.length > 0 && <section className="upload-card workflow-stack">
        <h2>{t("History")}</h2>
        <ul>{record.history.map((item, index) => <li key={index}>{date(item.at)} · {t(item.action.replaceAll("_", " "))} · {item.actor}{item.detail && ` · ${t(item.detail)}`}</li>)}</ul>
      </section>}
    </>}
  </div>;
}
