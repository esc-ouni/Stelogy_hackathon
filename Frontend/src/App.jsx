import { SignIn, SignUp, UserButton, useAuth, useUser } from "@clerk/react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";

const API_URL = import.meta.env.VITE_API_URL || window.location.origin;

async function apiRequest(path, { token, ...options } = {}) {
  const headers = new Headers(options.headers || {});
  const accessToken = typeof token === "function" ? await token() : token;
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_URL}${path}`, { ...options, headers });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((item) => item.msg).join("; ")
      : result.detail;
    throw new Error(detail || "The request could not be completed.");
  }
  return result;
}

function Brand({ compact = false }) {
  return (
    <Link className={`brand${compact ? " brand-compact" : ""}`} to="/">
      <span className="brand-mark" aria-hidden="true">F</span>
      {!compact && <span>formcraft</span>}
    </Link>
  );
}

function AuthPage({ mode }) {
  const isSignIn = mode === "sign-in";
  return (
    <main className="auth-page">
      <section className="auth-panel">
        <Brand />
        <div className="auth-content">
          <span className="eyebrow">HR WORKSPACE</span>
          <h1>{isSignIn ? "Make paperwork work for you." : "Create your HR account."}</h1>
          <p className="muted">Manage form reviews, complete assessments, and collect employer responses.</p>
          <div className="clerk-auth">
            {isSignIn
              ? <SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" fallbackRedirectUrl="/dashboard" />
              : <SignUp routing="path" path="/sign-up" signInUrl="/sign-in" fallbackRedirectUrl="/dashboard" />}
          </div>
        </div>
        <span className="auth-copyright">© 2026 Formcraft</span>
      </section>
      <aside className="auth-art">
        <div className="art-glow" />
        <div className="art-copy">
          <span className="art-pill"><span className="status-dot" /> DOCUMENTS, REIMAGINED</span>
          <h2>From static pages<br />to <em>smart experiences.</em></h2>
          <p>Review every form before sharing it with employers.</p>
          <div className="paper-preview">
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

function AppShell({ children, email }) {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <div className="workspace-switcher">
          <span className="workspace-avatar">{(email?.[0] || "H").toUpperCase()}</span>
          <span className="workspace-name"><strong>HR workspace</strong><small>{email}</small></span>
        </div>
        <span className="nav-heading">WORKSPACE</span>
        <nav className="side-nav" aria-label="Main navigation">
          <Link className="nav-link" to="/dashboard"><span className="nav-icon">▦</span> Forms</Link>
          <Link className="nav-link" to="/generate"><span className="nav-icon">＋</span> Create a form</Link>
        </nav>
        <div className="sidebar-bottom">
          <div className="help-card"><span className="help-icon">?</span><strong>Secure workspace</strong><span>Forms are private to your account</span></div>
          <div className="profile-button">
            <UserButton />
            <span className="profile-copy"><strong>{email}</strong><small>Manage account</small></span>
          </div>
        </div>
      </aside>
      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumb"><span>HR workspace</span><span className="breadcrumb-divider">/</span><strong>Forms</strong></div>
          <div className="topbar-right"><span className="top-avatar">{(email?.[0] || "H").toUpperCase()}</span></div>
        </header>
        {children}
      </main>
    </div>
  );
}

function Dashboard({ token }) {
  const navigate = useNavigate();
  const [forms, setForms] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [emailInvitations, setEmailInvitations] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([
      apiRequest("/api/forms", { token }),
      apiRequest("/api/form-generation-jobs", { token }),
      apiRequest("/api/form-email-invitations", { token }),
    ])
      .then(([formResult, jobResult, invitationResult]) => {
        if (active) {
          setForms(formResult);
          setJobs(jobResult);
          setEmailInvitations(invitationResult);
        }
      })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [token]);

  const pendingCount = forms.filter((form) => form.status === "pending_review").length;
  const approvedCount = forms.length - pendingCount;

  return (
    <div className="page-content dashboard-page">
      <div className="welcome-row">
        <div><span className="eyebrow">HR FORM MANAGEMENT</span><h1>Your workspace</h1><p className="muted">Review forms and manage employer responses.</p></div>
        <button className="button button-primary" onClick={() => navigate("/generate")}><span className="button-plus">＋</span> Create a form</button>
      </div>
      <section className="welcome-banner">
        <div className="banner-copy"><span className="banner-kicker">REVIEW BEFORE SHARING</span><h2>Requirements to<br /><em>ready-to-send forms.</em></h2><p>Approve a draft, complete it, and invite employers securely.</p><button className="button button-light" onClick={() => navigate("/generate")}>Create a form <span>→</span></button></div>
        <div className="banner-art" aria-hidden="true"><div className="banner-circle circle-one" /><div className="banner-circle circle-two" /><div className="banner-doc"><div className="doc-fold" /><span /><span /><span /><div className="doc-field" /><span /><span className="doc-short" /><div className="doc-action" /></div><div className="floating-check">✓</div><div className="floating-spark">✳</div></div>
        <span className="banner-orb" />
      </section>
      <div className="section-title-row"><div><h2>Overview</h2><p className="muted">Your saved forms and review progress</p></div></div>
      <section className="stats-grid" aria-label="Workspace statistics">
        <article className="stat-card"><div className="stat-top"><span>Total forms</span><span className="stat-icon violet">▤</span></div><strong>{forms.length}</strong><span className="stat-detail">Saved to your workspace</span></article>
        <article className="stat-card"><div className="stat-top"><span>Awaiting approval</span><span className="stat-icon blue">◷</span></div><strong>{pendingCount}</strong><span className="stat-detail">Review and approve to continue</span></article>
        <article className="stat-card"><div className="stat-top"><span>Approved</span><span className="stat-icon green">✓</span></div><strong>{approvedCount}</strong><span className="stat-detail">Ready for HR and employer responses</span></article>
      </section>
      <section className="recent-section">
        <div className="section-title-row"><div><h2>Email invitation tracking</h2><p className="muted">Only the assigned email recipient can verify and submit a form.</p></div></div>
        {emailInvitations.length ? (
          <div className="form-list">
            {emailInvitations.map((invitation) => (
              <Link className="form-list-item" to={`/forms/${invitation.form_id}`} key={invitation.id}>
                <span className="form-list-icon">↗</span>
                <span className="form-list-copy">
                  <strong>{invitation.form_title}</strong>
                  <small>{invitation.recipient_email}{invitation.first_name ? ` · ${invitation.first_name} ${invitation.last_name}` : ""}</small>
                </span>
                <span className={`status-pill ${invitation.status}`}>{invitation.status === "in_progress" ? "In progress" : invitation.status === "submitted" ? "Submitted" : "Sent"}</span>
                <span className="form-list-arrow">→</span>
              </Link>
            ))}
          </div>
        ) : <div className="empty-state compact-empty"><strong>No email invitations yet</strong><p>Send an approved form to an employer by email to track their response here.</p></div>}
      </section>
      <section className="recent-section">
        <div className="section-title-row"><div><h2>Your forms</h2><p className="muted">Review status and employer response progress</p></div></div>
        {error && <div className="message message-error" role="alert">{error}</div>}
        {forms.length ? (
          <div className="form-list">
            {forms.map((form) => (
              <Link className="form-list-item" to={`/forms/${form.id}`} key={form.id}>
                <span className="form-list-icon">▤</span>
                <span className="form-list-copy"><strong>{form.title}</strong><small>{form.fields.length} fields · Created {new Date(form.created_at).toLocaleDateString()}</small></span>
                <span className={`status-pill ${form.status}`}>{form.status === "approved" ? "Approved" : "Needs review"}</span>
                <span className="form-list-arrow">→</span>
              </Link>
            ))}
          </div>
        ) : !error ? (
          <div className="empty-state"><div className="empty-icon">▤</div><strong>No forms yet</strong><p>Generate a draft from a DOCX to begin the review workflow.</p><button className="button button-outline" onClick={() => navigate("/generate")}>Create a form <span>→</span></button></div>
        ) : null}
      </section>
      <section className="recent-section">
        <div className="section-title-row"><div><h2>Recent generation jobs</h2><p className="muted">Queued and completed form-generation tasks</p></div></div>
        {jobs.length ? <div className="form-list">{jobs.map((job) => (
          <div className="form-list-item" key={job.id}>
            <span className="form-list-icon">◷</span>
            <span className="form-list-copy"><strong>{job.source_filename}</strong><small>{job.error || new Date(job.created_at).toLocaleString()}</small></span>
            <span className={`status-pill ${job.status}`}>{job.status}</span>
            {job.form_id && <Link className="form-list-arrow" to={`/forms/${job.form_id}`}>Review →</Link>}
          </div>
        ))}</div> : <p className="preview-empty">No generation jobs yet.</p>}
      </section>
    </div>
  );
}

function GeneratePage({ token }) {
  const fileInput = useRef(null);
  const [file, setFile] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [aiModels, setAiModels] = useState([]);
  const [selectedModel, setSelectedModel] = useState("");
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState("");
  const [modelLoadAttempt, setModelLoadAttempt] = useState(0);
  const [job, setJob] = useState(() => {
    const jobId = sessionStorage.getItem("active-generation-job-id");
    return jobId ? { id: jobId, status: "queued" } : null;
  });
  const [isSubmitting, setIsSubmitting] = useState(
    () => Boolean(sessionStorage.getItem("active-generation-job-id")),
  );
  const [activity, setActivity] = useState([]);
  const [streamedOutput, setStreamedOutput] = useState("");
  const [diagnostics, setDiagnostics] = useState([]);
  const [completedForm, setCompletedForm] = useState(null);

  useEffect(() => {
    let active = true;
    setModelsLoading(true);
    setModelsError("");
    apiRequest("/api/ai/models", { token })
      .then((result) => {
        if (!Array.isArray(result.models) || result.models.some((model) => typeof model !== "string" || !model)) {
          throw new Error("AI service returned an invalid model list.");
        }
        if (!result.models.length) {
          throw new Error("No AIHubMix models are currently available.");
        }
        if (!active) return;
        setAiModels(result.models);
        setSelectedModel((current) => (
          result.models.includes(current)
            ? current
            : result.models.includes(result.default_model)
              ? result.default_model
              : result.models[0]
        ));
      })
      .catch((requestError) => {
        if (active) {
          setAiModels([]);
          setSelectedModel("");
          setModelsError(requestError.message);
        }
      })
      .finally(() => {
        if (active) setModelsLoading(false);
      });
    return () => { active = false; };
  }, [token, modelLoadAttempt]);

  function chooseFile(candidate) {
    if (isSubmitting) return;
    setError("");
    setStatus("");
    setJob(null);
    setActivity([]);
    setStreamedOutput("");
    setDiagnostics([]);
    setCompletedForm(null);
    sessionStorage.removeItem("active-generation-job-id");
    if (candidate && !candidate.name.toLowerCase().endsWith(".docx")) {
      setFile(null);
      setError("Please choose a DOCX file.");
      return;
    }
    if (candidate && candidate.size > 20 * 1024 * 1024) {
      setFile(null);
      setError("DOCX files must be 20 MB or smaller.");
      return;
    }
    setFile(candidate || null);
  }

  async function handleGenerate() {
    if (!file || isSubmitting) return;
    setError("");
    setActivity([]);
    setStreamedOutput("");
    setDiagnostics([]);
    setCompletedForm(null);
    setIsSubmitting(true);
    setStatus("Uploading document to the generation queue…");
    const body = new FormData();
    body.append("file", file);
    body.append("model", selectedModel);
    try {
      const newJob = await apiRequest("/api/forms/generate", {
        token,
        method: "POST",
        body,
      });
      setJob(newJob);
      setActivity(["Document accepted and queued."]);
      if (newJob.status === "failed") {
        setError(newJob.error || "The generation job could not be queued.");
        setStatus("");
        setIsSubmitting(false);
        return;
      }
      sessionStorage.setItem("active-generation-job-id", newJob.id);
      setStatus("Generation queued. You will be notified when it is complete.");
    } catch (requestError) {
      setError(requestError.message);
      setStatus("");
      setIsSubmitting(false);
    }
  }

  useEffect(() => {
    if (!job?.id || ["completed", "failed"].includes(job.status)) return undefined;
    let active = true;
    let terminal = false;
    let socket;
    let retryTimer;

    async function applyJobUpdate(updatedJob, form) {
      if (!active || terminal || updatedJob?.id !== job.id) return;
      setJob(updatedJob);
      if (updatedJob.status === "processing") {
        setStatus("Generating your form…");
        return;
      }
      if (updatedJob.status === "queued") {
        setStatus("Generation queued. You will be notified when it is complete.");
        return;
      }
      if (updatedJob.status === "failed") {
        terminal = true;
        sessionStorage.removeItem("active-generation-job-id");
        setError(updatedJob.error || "Form generation failed.");
        setStatus("");
        setIsSubmitting(false);
        socket?.close();
        return;
      }
      if (updatedJob.status === "completed") {
        terminal = true;
        sessionStorage.removeItem("active-generation-job-id");
        setStatus("Form generated and saved. Review it before approval.");
        setIsSubmitting(false);
        socket?.close();
        if (form) {
          setCompletedForm(form);
        } else if (updatedJob.form_id) {
          try {
            setCompletedForm(await apiRequest(`/api/forms/${updatedJob.form_id}`, { token }));
          } catch (requestError) {
            setError(requestError.message);
          }
        }
      }
    }

    async function refreshJob() {
      try {
        const currentJob = await apiRequest(`/api/form-generation-jobs/${job.id}`, { token });
        await applyJobUpdate(currentJob);
      } catch (requestError) {
        if (active) setError(requestError.message);
      }
    }

    async function connect() {
      if (!active || terminal) return;
      try {
        const socketToken = typeof token === "function" ? await token() : token;
        if (!active || terminal) return;
        const socketUrl = `${API_URL.replace(/^http/, "ws").replace(/\/$/, "")}/api/ws/form-generation?token=${encodeURIComponent(socketToken)}`;
        socket = new WebSocket(socketUrl);
      } catch (requestError) {
        if (active) {
          setError(requestError.message);
          retryTimer = setTimeout(connect, 2000);
        }
        return;
      }
      socket.onopen = () => { void refreshJob(); };
      socket.onmessage = (event) => {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          setError("Received an invalid job notification.");
          return;
        }
        if (message.job_id && message.job_id !== job.id) return;
        if (message.type === "job_update") {
          void applyJobUpdate(message.job, message.form);
        } else if (message.type === "progress") {
          setActivity((current) => [...current, message.message]);
          setStatus(message.message);
        } else if (message.type === "output_delta") {
          setStreamedOutput((current) => current + message.text);
        } else if (message.type === "diagnostic") {
          setDiagnostics((current) => [...current, message.data]);
        }
      };
      socket.onerror = () => socket.close();
      socket.onclose = () => {
        if (active && !terminal) {
          setStatus("Reconnecting to generation notifications…");
          retryTimer = setTimeout(() => { void connect(); }, 2000);
        }
      };
    }

    void connect();
    return () => {
      active = false;
      clearTimeout(retryTimer);
      socket?.close();
    };
  }, [job?.id, token]);

  return (
    <div className="page-content generate-page">
      <div className="generate-heading"><span className="eyebrow">FORM BUILDER</span><h1>Create a new form</h1><p className="muted">Generate a draft for HR review before sharing it with employers.</p></div>
      <div className="stepper"><div className="step active"><span>1</span><div><strong>Upload document</strong><small>Add your source DOCX file</small></div></div><span className="step-line" /><div className="step"><span>2</span><div><strong>HR review</strong><small>Approve the generated draft</small></div></div><span className="step-line" /><div className="step"><span>3</span><div><strong>Collect responses</strong><small>Invite employers to respond</small></div></div></div>
      <section className="upload-card">
        <div className="upload-card-heading"><div><h2>Upload your document</h2><p className="muted">Choose a DOCX form to convert into interactive fields.</p></div><span className="file-format">.DOCX</span></div>
        <div className="model-selector">
          <label htmlFor="ai-model">AIHubMix model</label>
          <select
            id="ai-model"
            value={selectedModel}
            disabled={modelsLoading || !aiModels.length || isSubmitting}
            onChange={(event) => setSelectedModel(event.target.value)}
          >
            {aiModels.length
              ? aiModels.map((model) => <option value={model} key={model}>{model}</option>)
              : <option value="">No model available</option>}
          </select>
          {modelsLoading && <small>Loading available models…</small>}
          {modelsError && (
            <div className="model-selector-error" role="alert">
              <span>{modelsError}</span>
              <button
                type="button"
                className="inline-button"
                disabled={modelsLoading}
                onClick={() => setModelLoadAttempt((attempt) => attempt + 1)}
              >
                Retry
              </button>
            </div>
          )}
        </div>
        <div
          className={`drop-zone${dragging ? " dragging" : ""}${file ? " has-file" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => { event.preventDefault(); setDragging(false); chooseFile(event.dataTransfer.files[0]); }}
        >
          <input ref={fileInput} className="visually-hidden" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" disabled={isSubmitting} onChange={(event) => chooseFile(event.target.files[0])} />
          <div className="upload-icon">{file ? "▤" : "↑"}</div>
          {file ? <><strong>{file.name}</strong><span>{(file.size / 1024 / 1024).toFixed(2)} MB · Ready to upload</span><button type="button" className="text-button change-file" onClick={() => fileInput.current?.click()}>Choose a different file</button></> : <><strong>Drop your document here</strong><span>or <button type="button" className="inline-button" onClick={() => fileInput.current?.click()}>browse files</button> from your computer</span><small>DOCX files only · Max 20 MB</small></>}
        </div>
        {error && <div className="message message-error" role="alert">{error}</div>}
        {status && <div className="message message-info" role="status">{status}</div>}
        <div className="upload-footer"><span><span className="info-icon">i</span> Generated forms are private to your HR account.</span><button className="button button-primary" disabled={!file || !selectedModel || modelsLoading || isSubmitting} onClick={handleGenerate}>{isSubmitting ? "Queued…" : "Generate draft"} <span>✳</span></button></div>
      </section>
      {(job || activity.length > 0 || streamedOutput || completedForm) && (
        <section className="generated-preview stream-preview">
          <div className="generated-preview-heading"><div><span className="eyebrow">LIVE GENERATION</span><h2>{completedForm ? completedForm.title : "Building your form"}</h2><p>Progress updates and generated form content stream here. Private model reasoning is not shown.</p></div></div>
          <ol className="stream-activity">{activity.map((message, index) => <li key={`${message}-${index}`}>{message}</li>)}</ol>
          {streamedOutput && <pre className="stream-output" aria-label="Generated form output">{streamedOutput}</pre>}
          {diagnostics.length > 0 && <details className="stream-diagnostics" open={Boolean(error)}><summary>Provider stream diagnostics ({diagnostics.length})</summary><pre>{diagnostics.map((entry) => JSON.stringify(entry, null, 2)).join("\n")}</pre></details>}
          {completedForm && <Link className="button button-primary" to={`/forms/${completedForm.id}`}>Review saved draft <span>→</span></Link>}
        </section>
      )}
    </div>
  );
}

function FormEntry({ fields, onSubmit, submitLabel }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const formData = new FormData(event.currentTarget);
    const responses = {};
    for (const field of fields) {
      if (field.type === "checkbox" && field.options?.length) {
        responses[field.name] = formData.getAll(field.name);
      } else if (field.type === "checkbox") {
        responses[field.name] = formData.has(field.name);
      } else {
        responses[field.name] = formData.get(field.name) || "";
      }
    }
    try {
      await onSubmit(responses);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  function renderControl(field) {
    if (field.type === "textarea") {
      return <textarea id={field.name} name={field.name} placeholder={field.placeholder || ""} rows={3} required={field.required} />;
    }
    if (field.type === "select") {
      return (
        <select id={field.name} name={field.name} defaultValue="" required={field.required}>
          <option value="" disabled>Select an option</option>
          {(field.options || []).map((option) => <option value={option} key={option}>{option}</option>)}
        </select>
      );
    }
    if (field.type === "checkbox" && field.options?.length) {
      return <div className="preview-options">{field.options.map((option) => <label key={option}><input type="checkbox" name={field.name} value={option} /> {option}</label>)}</div>;
    }
    if (field.type === "radio") {
      return <div className="preview-options">{(field.options || []).map((option) => <label key={option}><input type="radio" name={field.name} value={option} required={field.required} /> {option}</label>)}</div>;
    }
    if (field.type === "checkbox") {
      return <label className="preview-checkbox"><input id={field.name} name={field.name} type="checkbox" value="true" required={field.required} /> Yes</label>;
    }
    const inputType = field.type === "phone" ? "tel" : field.type;
    return <input id={field.name} name={field.name} type={inputType} placeholder={field.placeholder || ""} required={field.required} />;
  }

  return (
    <form className="preview-form" onSubmit={handleSubmit}>
      {fields.map((field) => (
        <div className="preview-field" key={field.name}>
          <label htmlFor={field.name}>{field.label}{field.required && <span className="required-mark"> *</span>}</label>
          {renderControl(field)}
        </div>
      ))}
      {error && <div className="message message-error" role="alert">{error}</div>}
      <button type="submit" className="button button-primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button>
    </form>
  );
}

function submissionsUrl(formId, filters) {
  if (!filters.length) return `/api/forms/${formId}/submissions`;
  return `/api/forms/${formId}/submissions?filters=${encodeURIComponent(JSON.stringify(filters))}`;
}

function buildSubmissionFilters(form, values) {
  if (!form.storage_schema) return [];
  return form.storage_schema.fields.flatMap((storageField) => {
    const formField = form.fields.find((field) => field.name === storageField.name);
    const value = values[storageField.name] || {};
    if (formField?.type === "select" || formField?.type === "radio") {
      return value.value ? [{
        field: storageField.name,
        operator: "eq",
        value: value.value,
      }] : [];
    }
    if (storageField.storage_type === "text_array") {
      return value.value ? [{
        field: storageField.name,
        operator: "contains",
        value: [value.value],
      }] : [];
    }
    if (storageField.storage_type === "number") {
      const filters = [];
      if (value.min !== undefined && value.min !== "") {
        const minimum = Number(value.min);
        if (Number.isFinite(minimum)) {
          filters.push({ field: storageField.name, operator: "gte", value: minimum });
        }
      }
      if (value.max !== undefined && value.max !== "") {
        const maximum = Number(value.max);
        if (Number.isFinite(maximum)) {
          filters.push({ field: storageField.name, operator: "lte", value: maximum });
        }
      }
      return filters;
    }
    if (storageField.storage_type === "date") {
      const filters = [];
      if (value.from) filters.push({ field: storageField.name, operator: "gte", value: value.from });
      if (value.to) filters.push({ field: storageField.name, operator: "lte", value: value.to });
      return filters;
    }
    if (storageField.storage_type === "boolean") {
      return value.value === "true" || value.value === "false"
        ? [{ field: storageField.name, operator: "eq", value: value.value === "true" }]
        : [];
    }
    return value.value?.trim()
      ? [{
        field: storageField.name,
        operator: "contains",
        value: value.value.trim(),
      }]
      : [];
  });
}

function FormDetailPage({ token }) {
  const { formId } = useParams();
  const [form, setForm] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [filterValues, setFilterValues] = useState({});
  const [appliedFilters, setAppliedFilters] = useState([]);
  const [emailInvitations, setEmailInvitations] = useState([]);
  const [recipientEmail, setRecipientEmail] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [filtersBusy, setFiltersBusy] = useState(false);

  async function loadForm(filters = appliedFilters) {
    const [formResult, submissionResult, invitationResult] = await Promise.all([
      apiRequest(`/api/forms/${formId}`, { token }),
      apiRequest(submissionsUrl(formId, filters), { token }),
      apiRequest(`/api/forms/${formId}/email-invitations`, { token }),
    ]);
    setForm(formResult);
    setSubmissions(submissionResult);
    setEmailInvitations(invitationResult);
  }

  function updateFilterValue(name, key, value) {
    setFilterValues((current) => ({
      ...current,
      [name]: { ...current[name], [key]: value },
    }));
  }

  async function applySubmissionFilters(event) {
    event.preventDefault();
    const nextFilters = buildSubmissionFilters(form, filterValues);
    setFiltersBusy(true);
    setError("");
    try {
      const result = await apiRequest(submissionsUrl(formId, nextFilters), { token });
      setSubmissions(result);
      setAppliedFilters(nextFilters);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setFiltersBusy(false);
    }
  }

  async function clearSubmissionFilters() {
    setFilterValues({});
    setFiltersBusy(true);
    setError("");
    try {
      const result = await apiRequest(submissionsUrl(formId, []), { token });
      setSubmissions(result);
      setAppliedFilters([]);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setFiltersBusy(false);
    }
  }

  useEffect(() => {
    let active = true;
    setFilterValues({});
    setAppliedFilters([]);
    Promise.all([
      apiRequest(`/api/forms/${formId}`, { token }),
      apiRequest(`/api/forms/${formId}/submissions`, { token }),
      apiRequest(`/api/forms/${formId}/email-invitations`, { token }),
    ]).then(([formResult, submissionResult, invitationResult]) => {
      if (active) {
        setForm(formResult);
        setSubmissions(submissionResult);
        setEmailInvitations(invitationResult);
      }
    }).catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [formId, token]);

  async function approveForm() {
    setBusy(true);
    setError("");
    try {
      const updated = await apiRequest(`/api/forms/${formId}/approve`, { token, method: "POST" });
      setForm(updated);
      setNotice("Form approved. You can now submit an HR response or email it to employers.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitAsHR(responses) {
    await apiRequest(`/api/forms/${formId}/submissions/hr`, {
      token,
      method: "POST",
      body: JSON.stringify({ responses }),
    });
    await loadForm();
    setNotice("Your HR response has been saved.");
  }

  async function sendInvitation(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/api/forms/${formId}/email-invitations`, {
        token,
        method: "POST",
        body: JSON.stringify({ email: recipientEmail }),
      });
      setRecipientEmail("");
      setNotice("Invitation email sent. The recipient must also verify a code sent to that email address.");
      await loadForm();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  if (error && !form) return <div className="page-content"><div className="message message-error" role="alert">{error}</div><Link to="/dashboard" className="text-button">Back to forms</Link></div>;
  if (!form) return <div className="page-content"><p className="muted">Loading form…</p></div>;

  return (
    <div className="page-content generate-page">
      <Link to="/dashboard" className="back-link">← All forms</Link>
      <div className="form-detail-heading">
        <div><span className="eyebrow">FORM REVIEW</span><h1>{form.title}</h1><p className="muted">{form.description}</p></div>
        <span className={`status-pill ${form.status}`}>{form.status === "approved" ? "Approved" : "Needs review"}</span>
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {notice && <div className="message message-info" role="status">{notice}</div>}
      <section className="upload-card">
        <div className="upload-card-heading"><div><h2>Review the form</h2><p className="muted">{form.fields.length} fields generated from the source document.</p></div></div>
        {form.fields.length ? <div className="form-review-fields">{form.fields.map((field) => <div className="review-field" key={field.name}><div><strong>{field.label}{field.required && <span className="required-mark"> *</span>}</strong><small>{field.type}{field.options?.length ? ` · ${field.options.join(", ")}` : ""}</small></div><span className="review-required">{field.required ? "Required" : "Optional"}</span></div>)}</div> : <p className="preview-empty">This form has no fields to review.</p>}
        {form.status === "pending_review" && <div className="upload-footer"><span>Approve this draft to enable submissions and employer invitations.</span><button className="button button-primary" disabled={busy} onClick={approveForm}>{busy ? "Approving…" : "Approve form"} <span>✓</span></button></div>}
      </section>
      {form.status === "approved" && (
        <>
          <section className="generated-preview">
            <div className="generated-preview-heading"><div><span className="eyebrow">HR RESPONSE</span><h2>Complete this form as HR</h2><p>Your answers are stored separately from employer submissions.</p></div></div>
            <FormEntry fields={form.fields} onSubmit={submitAsHR} submitLabel="Save HR response" />
          </section>
          <section className="upload-card employer-invite-card">
            <div className="upload-card-heading"><div><h2>Send form by email</h2><p className="muted">A private link goes to this address. Opening a forwarded link alone is not enough to access the form.</p></div></div>
            <form className="assignment-form" onSubmit={sendInvitation}>
              <label htmlFor="employer-email">Employer email</label>
              <div className="invite-link-row">
                <input id="employer-email" type="email" value={recipientEmail} onChange={(event) => setRecipientEmail(event.target.value)} required placeholder="employer@company.com" />
                <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Sending…" : "Send invitation"}</button>
              </div>
            </form>
            <div className="assignment-list">
              <h3>Employer invitations</h3>
              {emailInvitations.length ? emailInvitations.map((invitation) => (
                <div className="assignment-row" key={invitation.id}>
                  <span><strong>{invitation.recipient_email}</strong><small>{invitation.first_name ? `${invitation.first_name} ${invitation.last_name}` : "Name pending email verification"}</small></span>
                  <span className={`status-pill ${invitation.status}`}>{invitation.status === "in_progress" ? "In progress" : invitation.status === "submitted" ? "Submitted" : "Sent"}</span>
                </div>
              )) : <p className="preview-empty">No employer invitations sent yet.</p>}
            </div>
          </section>
        </>
      )}
      <section className="recent-section">
        <div className="section-title-row"><div><h2>Submitted responses</h2><p className="muted">HR and employer responses stored for this form</p></div><span className="field-count">{submissions.length} total</span></div>
        {form.storage_schema && (
          <form className="submission-filters" onSubmit={applySubmissionFilters}>
            {form.storage_schema.fields.map((storageField) => {
              const field = form.fields.find((item) => item.name === storageField.name);
              const values = filterValues[storageField.name] || {};
              return (
                <div className="submission-filter" key={storageField.name}>
                  <label htmlFor={`filter-${storageField.name}`}>{field?.label || storageField.name}</label>
                  {field?.type === "select" || field?.type === "radio" || storageField.storage_type === "text_array" ? (
                    <select
                      id={`filter-${storageField.name}`}
                      value={values.value || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                    >
                      <option value="">All</option>
                      {(field?.options || []).map((option) => <option key={option} value={option}>{option}</option>)}
                    </select>
                  ) : storageField.storage_type === "number" ? (
                    <div className="filter-range">
                      <input
                        aria-label={`${field?.label || storageField.name} minimum`}
                        type="number"
                        value={values.min || ""}
                        onChange={(event) => updateFilterValue(storageField.name, "min", event.target.value)}
                        placeholder="Min"
                      />
                      <input
                        aria-label={`${field?.label || storageField.name} maximum`}
                        type="number"
                        value={values.max || ""}
                        onChange={(event) => updateFilterValue(storageField.name, "max", event.target.value)}
                        placeholder="Max"
                      />
                    </div>
                  ) : storageField.storage_type === "date" ? (
                    <div className="filter-range">
                      <input
                        aria-label={`${field?.label || storageField.name} start date`}
                        type="date"
                        value={values.from || ""}
                        onChange={(event) => updateFilterValue(storageField.name, "from", event.target.value)}
                      />
                      <input
                        aria-label={`${field?.label || storageField.name} end date`}
                        type="date"
                        value={values.to || ""}
                        onChange={(event) => updateFilterValue(storageField.name, "to", event.target.value)}
                      />
                    </div>
                  ) : storageField.storage_type === "boolean" ? (
                    <select
                      id={`filter-${storageField.name}`}
                      value={values.value || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                    >
                      <option value="">All</option>
                      <option value="true">Yes</option>
                      <option value="false">No</option>
                    </select>
                  ) : (
                    <input
                      id={`filter-${storageField.name}`}
                      type="search"
                      value={values.value || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                      placeholder="Contains…"
                    />
                  )}
                </div>
              );
            })}
            <div className="submission-filter-actions">
              <button className="button button-primary" type="submit" disabled={filtersBusy}>{filtersBusy ? "Filtering…" : "Apply filters"}</button>
              <button className="button button-outline" type="button" onClick={clearSubmissionFilters} disabled={filtersBusy}>Clear</button>
            </div>
          </form>
        )}
        {form.status === "approved" && !form.storage_schema && (
          <p className="preview-empty">Filters are available for forms approved after typed storage was enabled.</p>
        )}
        {submissions.length ? (
          <div className="submission-list">
            {submissions.map((submission) => (
              <article className="submission-card" key={submission.id}>
                <div className="submission-heading"><strong>{submission.respondent_type === "hr" ? "HR response" : `Employer response${submission.employer_email ? ` · ${submission.employer_email}` : submission.employer_number ? ` · ${submission.employer_number}` : ""}${submission.employer_first_name ? ` · ${submission.employer_first_name} ${submission.employer_last_name}` : ""}`}</strong><small>{new Date(submission.submitted_at).toLocaleString()}</small></div>
                {Object.entries(submission.responses).map(([name, value]) => {
                  const field = form.fields.find((item) => item.name === name);
                  return <div className="submission-answer" key={name}><span>{field?.label || name}</span><strong>{Array.isArray(value) ? value.join(", ") : String(value)}</strong></div>;
                })}
              </article>
            ))}
          </div>
        ) : <div className="empty-state compact-empty"><strong>No responses yet</strong><p>HR and employer submissions will appear here.</p></div>}
      </section>
    </div>
  );
}

function EmailFormInvitationPage() {
  const { token } = useParams();
  const [invitation, setInvitation] = useState(null);
  const [codeSent, setCodeSent] = useState(false);
  const [code, setCode] = useState("");
  const [accessToken, setAccessToken] = useState("");
  const [requiresProfile, setRequiresProfile] = useState(false);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [form, setForm] = useState(null);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    setInvitation(null);
    setCodeSent(false);
    setCode("");
    setAccessToken("");
    setRequiresProfile(false);
    setFirstName("");
    setLastName("");
    setForm(null);
    setSubmitted(false);
    setError("");
    setNotice("");
    apiRequest(`/api/public/form-invitations/${token}`)
      .then((result) => { if (active) setInvitation(result); })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [token]);

  async function loadForm(sessionToken) {
    const result = await apiRequest(`/api/public/form-invitations/${token}/form`, { token: sessionToken });
    setForm(result);
  }

  async function requestCode() {
    setBusy(true);
    setError("");
    setCodeSent(true);
    try {
      const result = await apiRequest(`/api/public/form-invitations/${token}/request-code`, { method: "POST" });
      setNotice(`A verification code was sent to ${result.recipient_hint}.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function verifyCode(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest(`/api/public/form-invitations/${token}/verify`, {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      setAccessToken(result.access_token);
      setRequiresProfile(result.requires_profile);
      if (!result.requires_profile) await loadForm(result.access_token);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function completeProfile(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest(`/api/public/form-invitations/${token}/profile`, {
        token: accessToken,
        method: "PUT",
        body: JSON.stringify({ first_name: firstName, last_name: lastName }),
      });
      setAccessToken(result.access_token);
      setRequiresProfile(false);
      await loadForm(result.access_token);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function submit(responses) {
    await apiRequest(`/api/public/form-invitations/${token}/submissions`, {
      token: accessToken,
      method: "POST",
      body: JSON.stringify({ responses }),
    });
    setSubmitted(true);
  }

  return (
    <main className="public-form-page">
      <Brand />
      <section className="generated-preview public-form-card">
        {error && <div className="message message-error" role="alert">{error}</div>}
        {!invitation ? !error && <p className="muted">Loading invitation…</p> : submitted ? <>
          <div className="empty-icon">✓</div>
          <h1>Response submitted</h1>
          <p className="muted">Your response has been saved. HR can now review it.</p>
        </> : requiresProfile ? <>
          <span className="eyebrow">FIRST-TIME RECIPIENT</span>
          <h1>Confirm your name</h1>
          <p className="muted">Add your first and last name to continue to the assigned form.</p>
          <form className="auth-form" onSubmit={completeProfile}>
            <label htmlFor="invited-first-name">First name</label>
            <input id="invited-first-name" autoComplete="given-name" value={firstName} onChange={(event) => setFirstName(event.target.value)} required />
            <label htmlFor="invited-last-name">Last name</label>
            <input id="invited-last-name" autoComplete="family-name" value={lastName} onChange={(event) => setLastName(event.target.value)} required />
            <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Saving…" : "Continue"} <span>→</span></button>
          </form>
        </> : form ? <>
          <span className="eyebrow">VERIFIED EMPLOYER</span>
          <h1>{form.form.title}</h1>
          <p className="muted">{form.form.description}</p>
          {form.status === "submitted"
            ? <p className="message message-info">This form has already been submitted.</p>
            : <FormEntry fields={form.form.fields} onSubmit={submit} submitLabel="Submit response" />}
        </> : codeSent ? <>
          <span className="eyebrow">VERIFY YOUR EMAIL</span>
          <h1>{invitation.form_title}</h1>
          <p className="muted">Enter the 8-digit code sent to {invitation.recipient_hint}. The link alone cannot open or submit this form.</p>
          {notice && <div className="message message-info" role="status">{notice}</div>}
          <form className="auth-form" onSubmit={verifyCode}>
            <label htmlFor="invitation-code">Email verification code</label>
            <input id="invitation-code" inputMode="numeric" pattern="[0-9]{8}" maxLength={8} autoComplete="one-time-code" value={code} onChange={(event) => setCode(event.target.value)} required />
            <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Verifying…" : "Verify and continue"} <span>→</span></button>
          </form>
          <button className="text-button resend-code-button" type="button" disabled={busy} onClick={requestCode}>Send another code</button>
        </> : <>
          <span className="eyebrow">PRIVATE EMPLOYER INVITATION</span>
          <h1>{invitation.form_title}</h1>
          <p className="muted">This invitation is intended for {invitation.recipient_hint}. To continue, request a one-time code sent to that email address.</p>
          <button className="button button-primary" type="button" disabled={busy} onClick={requestCode}>{busy ? "Sending code…" : "Email me a verification code"} <span>→</span></button>
        </>}
      </section>
    </main>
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

  useEffect(() => {
    localStorage.removeItem("access-token");
    localStorage.removeItem("account-email");
    if (isLoaded && !isSignedIn) sessionStorage.removeItem("active-generation-job-id");
  }, [isLoaded, isSignedIn]);

  if (!isLoaded) {
    return <main className="auth-page"><section className="auth-panel">Loading your workspace…</section></main>;
  }

  return (
    <Routes>
      <Route path="/respond/:token" element={<EmailFormInvitationPage />} />
      <Route path="/" element={<Navigate to={isSignedIn ? "/dashboard" : "/sign-in"} replace />} />
      <Route path="/sign-in/*" element={isSignedIn ? <Navigate to="/dashboard" replace /> : <AuthPage mode="sign-in" />} />
      <Route path="/sign-up/*" element={isSignedIn ? <Navigate to="/dashboard" replace /> : <AuthPage mode="sign-up" />} />
      <Route path="/dashboard" element={isSignedIn ? <AppShell email={email}><Dashboard token={getApiToken} /></AppShell> : <Navigate to="/sign-in" replace />} />
      <Route path="/generate" element={isSignedIn ? <AppShell email={email}><GeneratePage token={getApiToken} /></AppShell> : <Navigate to="/sign-in" replace />} />
      <Route path="/forms/:formId" element={isSignedIn ? <AppShell email={email}><FormDetailPage token={getApiToken} /></AppShell> : <Navigate to="/sign-in" replace />} />
      <Route path="*" element={<Navigate to={isSignedIn ? "/dashboard" : "/sign-in"} replace />} />
    </Routes>
  );
}
