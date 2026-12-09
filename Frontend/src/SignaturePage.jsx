import React, { useState } from "react";
import { apiRequest, downloadFile } from "./api.js";
import EmailAccess from "./EmailAccess.jsx";
import { useLanguage } from "./i18n.jsx";
import { Action, AnswerSummary, Feedback, Input } from "./workflow.jsx";

const path = "/api/public/signature";

function SignatureForm({ record, token, finish }) {
  const { t } = useLanguage();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");

  async function decide(action) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(path, { token, method: "POST", body: JSON.stringify({ action, reason: action === "refuse" ? reason : "" }) });
      finish(action === "sign" ? "Signature recorded." : "Refusal recorded.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <Feedback error={error} />
    <div className="invitation-identity"><span className="role-badge">{t(record.role)}</span><strong>{record.name}</strong><span>{record.email}</span></div>
    <h1>{record.title}</h1>
    {record.version && <p className="muted">{t("Locked dossier · Version {number}", { number: record.version })}</p>}
    {record.description && <p>{record.description}</p>}
    {record.digest && <details className="dossier-fingerprint"><summary>{t("Document fingerprint")}</summary><code>{record.digest}</code></details>}
    <p className="muted">{t("Review these answers before deciding. Signing records your decision and advances the workflow. Refusing stops the workflow.")}</p>
    <AnswerSummary document={record} />
    {record.attachments.map((file) => <Action key={file.id} onClick={() => downloadFile(`${path}/attachments/${file.id}`, token, file.filename).catch((failure) => setError(failure.message))}>{record.fields.find((field) => field.name === file.field_name)?.label} {file.filename}</Action>)}
    <Input label={t("Reason if refusing (optional)")} maxLength={800} value={reason} onChange={(e) => setReason(e.target.value)} />
    <div className="workflow-actions">
      <Action primary disabled={busy} onClick={() => decide("sign")}>{t("Sign document")}</Action>
      <Action disabled={busy} onClick={() => decide("refuse")}>{t("Refuse signature")}</Action>
    </div>
  </>;
}

export default function SignaturePage() {
  return <EmailAccess path={path}>{(access) => <SignatureForm {...access} />}</EmailAccess>;
}
