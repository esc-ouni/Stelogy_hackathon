import { useLanguage } from "./i18n.jsx";
import React, { useState } from "react";
import AnswersForm from "./AnswersForm.jsx";
import EmailAccess from "./EmailAccess.jsx";
import { apiRequest, downloadFile } from "./api.js";
import { Action, Feedback, Input } from "./workflow.jsx";

const path = "/api/public/request";

function InvitedForm({ record, token, setRecord, finish }) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function perform(task, onSuccess) {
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
    return perform(() => apiRequest(submit ? `${path}/submit` : path, {
      token, method: submit ? "POST" : "PUT", body: JSON.stringify({ responses }),
    }), () => {
      if (submit) {
        finish("Form submitted for validation.");
      } else {
        setRecord((current) => ({ ...current, responses }));
        setNotice("Draft saved.");
      }
    });
  }

  async function refreshAttachments() {
    const updated = await apiRequest(path, { token });
    setRecord(updated);
  }

  function upload(file, fieldName) {
    const body = new FormData();
    body.append("file", file);
    const query = fieldName ? `?field_name=${encodeURIComponent(fieldName)}` : "";
    return perform(() => apiRequest(`${path}/attachments${query}`, { token, method: "POST", body }), refreshAttachments);
  }

  return <>
    <div className="invitation-identity"><span className="role-badge">{t("Requester")}</span><span>{record.email}</span></div>
    <h1>{record.title}</h1>
    {record.description && <p>{record.description}</p>}
    <Feedback error={error} focus />
    {notice && <p role="status">{t(notice)}</p>}
    <AnswersForm fields={record.fields} initial={record.responses} onUpload={upload} busy={busy}
      onSave={(responses) => save(responses, false)} onSubmit={(responses) => save(responses, true)} />
    {(record.attachments.length > 0 || record.allow_attachments) && <div className="workflow-stack">
      <h2>{t("Attachments")}</h2>
      {record.attachments.map((file) => <div key={file.id} className="workflow-actions">
        <Action disabled={busy} onClick={() => downloadFile(`${path}/attachments/${file.id}`, token, file.filename).catch((failure) => setError(failure.message))}>{file.filename}</Action>
        <Action disabled={busy} onClick={() => perform(
          () => apiRequest(`${path}/attachments/${file.id}`, { token, method: "DELETE" }), refreshAttachments,
        )}>{t("Remove")}</Action>
      </div>)}
      {record.allow_attachments && <Input label={t("Add a PDF attachment (up to 5 MB)")} type="file" accept=".pdf,application/pdf" disabled={busy}
        onChange={(event) => {
          const file = event.target.files[0];
          if (file) upload(file);
          event.target.value = "";
        }} />}
    </div>}
  </>;
}

export default function RequestInvitationPage() {
  return <EmailAccess path={path}>{(access) => <InvitedForm {...access} />}</EmailAccess>;
}
