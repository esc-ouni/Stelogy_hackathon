import { useLanguage } from "./i18n.jsx";
import React, { useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "./api.js";
import ListPagination from "./ListPagination.jsx";
import { useImportJobs } from "./useImportJobs.js";
import { useRecord } from "./useRecord.js";
import { Action, Feedback } from "./workflow.jsx";

const jobLabels = {
  queued: "Queued for analysis",
  processing: "Analyzing Word document",
  completed: "Draft ready for review",
  failed: "Analysis incomplete",
};

export default function ImportPage({ token }) {
  const { t, language } = useLanguage();
  const [file, setFile] = useState(null);
  const [mode, setMode] = useState("ai");
  const [blankConfirmed, setBlankConfirmed] = useState(false);
  const [model, setModel] = useState("");
  const [showModels, setShowModels] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { page, addJob, hasActiveJobs, refreshError } = useImportJobs(token, language);
  const { record: catalog, error: catalogError, reload: reloadCatalog } = useRecord(
    showModels ? "/api/form-generation-models" : null, token,
  );

  async function startJob(path, body) {
    setError("");
    setBusy(true);
    try {
      const job = await apiRequest(path, { token, method: "POST", body });
      addJob(job);
      return true;
    } catch (failure) {
      setError(failure.message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function upload(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData();
    body.append("file", file);
    body.append("analyze", String(mode === "ai"));
    if (mode === "ai" && model) body.append("model", model);
    if (await startJob("/api/forms/generate", body)) {
      setFile(null);
      setBlankConfirmed(false);
      form.reset();
    }
  }

  function retry(jobId) {
    const body = new FormData();
    if (model) body.append("model", model);
    return startJob(`/api/form-generation-jobs/${jobId}/retry`, body);
  }

  return <div className="page-content workflow-page">
    <h1>{t("Import a Word template")}</h1>
    <form onSubmit={upload} className="upload-card workflow-stack">
      <label className="workflow-input">{t("Blank Word document (.docx, up to 20 MB)")}
        <input type="file" accept=".docx" required disabled={busy} onChange={(event) => {
          const selected = event.target.files[0];
          setFile(selected);
          if (selected && mode === "ai") setShowModels(true);
          setBlankConfirmed(false);
        }} />
      </label>
      <label className="workflow-input">{t("Import method")}<select value={mode} disabled={busy} onChange={(event) => {
        const method = event.target.value;
        setMode(method);
        if (file && method === "ai") setShowModels(true);
        setBlankConfirmed(false);
      }}>
        <option value="ai">{t("Analyze with AI")}</option><option value="manual">{t("Create a manual draft")}</option>
      </select></label>
      {mode === "ai" && <>
        <label className="workflow-input">{t("AI model")}
          <select value={model} disabled={busy} onChange={(event) => setModel(event.target.value)}>
            <option value="">{catalog?.default_model ? t("Default ({model})", { model: catalog.default_model }) : t("Use the default model")}</option>
            {catalog?.models.filter((id) => id !== catalog.default_model).map((id) => <option key={id} value={id}>{id}</option>)}
            {model && model !== catalog?.default_model && !catalog?.models.includes(model) && <option value={model}>{model}</option>}
          </select>
        </label>
        {!showModels && <Action disabled={busy} onClick={() => setShowModels(true)}>{t("Show available models")}</Action>}
        {showModels && !catalog && !catalogError && <p className="muted" role="status">{t("Loading AI models…")}</p>}
        {catalogError && <>
          <Feedback error={catalogError} />
          <Action disabled={busy} onClick={reloadCatalog}>{t("Retry loading models")}</Action>
        </>}
        <p className="muted">{t("AIHubMix receives the extracted document text. Review each proposed form before publishing.")}</p>
        <label><input type="checkbox" checked={blankConfirmed} disabled={busy} onChange={(event) => setBlankConfirmed(event.target.checked)} /> {t("I confirm this is a blank template with no completed HR responses.")}</label>
      </>}
      <button className="button button-primary" disabled={busy || !file || (mode === "ai" && !blankConfirmed)}>
        {t(busy ? "Uploading…" : mode === "ai" ? "Generate drafts" : "Create draft")}
      </button>
    </form>
    <Feedback error={error} />
    <Feedback error={refreshError} />
    {hasActiveJobs && <div className="message message-info">
      <p role="status">{t("Analysis continues in the background. You can leave this page and return to check your drafts.")}</p>
      <Link className="text-button" to="/templates">{t("Continue browsing")}</Link>
    </div>}
    {!page.records && page.loading && <p className="muted" role="status">{t("Loading imports…")}</p>}
    {page.records?.map((job) => <section key={job.id} className="upload-card workflow-stack">
      <h2>{job.source_filename}</h2>
      <span role="status">{t(jobLabels[job.status])}</span>
      {(job.status === "queued" || job.status === "processing") &&
        <div className="analysis-progress" role="progressbar" aria-label={t("AI analysis progress")} />}
      {job.model_id && <small className="muted">{t("Model")} · {job.model_id}</small>}
      {job.status === "processing" && <p className="muted">{t("If the model takes too long, the app will prepare fields from the Word document for review.")}</p>}
      {job.error && <p role="alert">{job.error}</p>}
      {job.form_ids.map((id, index) => <Link className="text-button" key={id} to={`/templates/${id}`}>{t("Review draft {number}", { number: index + 1 })}</Link>)}
      {job.error && ["failed", "completed"].includes(job.status) && <Action disabled={busy}
        onClick={() => retry(job.id)}>{t("Retry with selected model")}</Action>}
    </section>)}
    <ListPagination page={page} />
  </div>;
}
