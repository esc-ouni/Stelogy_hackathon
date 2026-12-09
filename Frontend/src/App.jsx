import { SignIn, SignUp, UserButton, useAuth } from "@clerk/react";
import React, { useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import TemplateEditor from "./components/TemplateEditor.jsx";
import GenerationProvider, { ACTIVE_GENERATION_JOB, GenerationContext } from "./components/GenerationProvider.jsx";
import FormSubmissionsPage from "./components/FormSubmissionsPage.jsx";
import SubmissionReviewsPage, { reviewLabels } from "./components/SubmissionReviewsPage.jsx";
import ApprovalSteps from "./components/ApprovalSteps.jsx";
import { AdminAccountsPage, CopyPublishedFormLink, MySubmissionsPage, PublishedFormPage, ValidFormsPage } from "./components/WorkspaceAccessPages.jsx";
import FormInvitations from "./components/FormInvitations.jsx";
import VerifyInvitedResponse from "./components/VerifyInvitedResponse.jsx";
import SignatureField from "./components/SignatureField.jsx";

const API_URL = (import.meta.env.VITE_API_URL || window.location.origin).replace(/\/+$/, "");

async function apiRequest(path, { token, responseType, ...options } = {}) {
  const headers = new Headers(options.headers || {});
  const accessToken = typeof token === "function" ? await token() : token;
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_URL}${path}`, { ...options, headers });
  if (response.ok && responseType === "blob") return response.blob();
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((item) => item.msg).join("; ")
      : result.detail;
    throw Object.assign(new Error(detail || "The request could not be completed."), { status: response.status });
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

function AuthPage({ mode, returnTo }) {
  const isAdminLogin = mode === "admin";
  const isSignIn = mode !== "sign-up";
  const redirect = isAdminLogin
    ? { forceRedirectUrl: "/admin" }
    : returnTo ? { forceRedirectUrl: returnTo } : { fallbackRedirectUrl: "/dashboard" };
  const suffix = returnTo ? `?returnTo=${encodeURIComponent(returnTo)}` : "";
  return (
    <main className="auth-page">
      <section className="auth-panel">
        <Brand />
        <div className="auth-content">
          <span className="eyebrow">HR WORKSPACE</span>
          <h1>{isAdminLogin ? "Administrator sign-in" : isSignIn ? "Make paperwork work for you." : "Create your HR account."}</h1>
          <p className="muted">{isAdminLogin ? "Use your verified administrator email." : "Manage form reviews and record HR responses."}</p>
          <div className="clerk-auth">
            {isSignIn
              ? <SignIn routing="path" path={isAdminLogin ? "/admin/login" : "/sign-in"} signUpUrl={isAdminLogin ? undefined : `/sign-up${suffix}`} {...redirect} />
              : <SignUp routing="path" path="/sign-up" signInUrl={`/sign-in${suffix}`} {...redirect} />}
          </div>
          {isAdminLogin ? <Link className="back-link" to="/sign-in">HR sign-in</Link> : <Link className="back-link" to="/admin/login">Administrator sign-in</Link>}
        </div>
        <span className="auth-copyright">© 2026 Formcraft</span>
      </section>
      <aside className="auth-art">
        <div className="art-glow" />
        <div className="art-copy">
          <span className="art-pill"><span className="status-dot" /> DOCUMENTS, REIMAGINED</span>
          <h2>From static pages<br />to <em>smart experiences.</em></h2>
          <p>Review every generated form before using it.</p>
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

function AppShell({ children, account }) {
  const { email, role } = account;
  const isAF = role === "af";
  const workspaceName = isAF ? "Administratif et Financier" : "HR workspace";
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <div className="workspace-switcher">
          <span className="workspace-avatar">{(email?.[0] || "H").toUpperCase()}</span>
          <span className="workspace-name"><strong>{role === "admin" ? "Administrator" : workspaceName}</strong><small>{email}</small></span>
        </div>
        <span className="nav-heading">WORKSPACE</span>
        <nav className="side-nav" aria-label="Main navigation">
          {role === "admin" && <>
            <Link className="nav-link" to="/admin"><span className="nav-icon">♙</span> Workspace accounts</Link>
            <Link className="nav-link" to="/dashboard"><span className="nav-icon">▦</span> Manage forms</Link>
            <Link className="nav-link" to="/generate"><span className="nav-icon">＋</span> Create a form</Link>
          </>}
          {!isAF && <Link className="nav-link" to="/validforms"><span className="nav-icon">▤</span> Valid forms</Link>}
          <Link className="nav-link" to="/reviews"><span className="nav-icon">✓</span> Submission reviews</Link>
          <Link className="nav-link" to="/my-submissions"><span className="nav-icon">◷</span> My responses</Link>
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
          <div className="breadcrumb"><span>{workspaceName}</span><span className="breadcrumb-divider">/</span><strong>{isAF ? "Reviews" : "Forms"}</strong></div>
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
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([
      apiRequest("/api/forms", { token }),
      apiRequest("/api/form-generation-jobs", { token }),
    ])
      .then(([formResult, jobResult]) => {
        if (active) {
          setForms(formResult);
          setJobs(jobResult);
        }
      })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [token]);

  const pendingCount = forms.filter((form) => form.status === "pending_review").length;
  const approvedCount = forms.filter((form) => form.status === "approved" && !form.superseded).length;

  return (
    <div className="page-content dashboard-page">
      <div className="welcome-row">
        <div><span className="eyebrow">HR FORM MANAGEMENT</span><h1>Your workspace</h1><p className="muted">Review forms and record HR responses.</p></div>
        <button className="button button-primary" onClick={() => navigate("/generate")}><span className="button-plus">＋</span> Create a form</button>
      </div>
      <section className="welcome-banner">
        <div className="banner-copy"><span className="banner-kicker">REVIEW BEFORE USE</span><h2>Requirements to<br /><em>ready-to-use forms.</em></h2><p>Approve a draft, then complete it as an HR user.</p><button className="button button-light" onClick={() => navigate("/generate")}>Create a form <span>→</span></button></div>
        <div className="banner-art" aria-hidden="true"><div className="banner-circle circle-one" /><div className="banner-circle circle-two" /><div className="banner-doc"><div className="doc-fold" /><span /><span /><span /><div className="doc-field" /><span /><span className="doc-short" /><div className="doc-action" /></div><div className="floating-check">✓</div><div className="floating-spark">✳</div></div>
        <span className="banner-orb" />
      </section>
      <div className="section-title-row"><div><h2>Overview</h2><p className="muted">Your saved forms and review progress</p></div></div>
      <section className="stats-grid" aria-label="Workspace statistics">
        <article className="stat-card"><div className="stat-top"><span>Total forms</span><span className="stat-icon violet">▤</span></div><strong>{forms.length}</strong><span className="stat-detail">Saved to your workspace</span></article>
        <article className="stat-card"><div className="stat-top"><span>Awaiting approval</span><span className="stat-icon blue">◷</span></div><strong>{pendingCount}</strong><span className="stat-detail">Review and approve to continue</span></article>
        <article className="stat-card"><div className="stat-top"><span>Approved</span><span className="stat-icon green">✓</span></div><strong>{approvedCount}</strong><span className="stat-detail">Ready for HR responses</span></article>
      </section>
      <section className="recent-section">
        <div className="section-title-row"><div><h2>Your forms</h2><p className="muted">Review status and HR response progress</p></div></div>
        {error && <div className="message message-error" role="alert">{error}</div>}
        {forms.length ? (
          <div className="form-list">
            {forms.map((form) => (
              <Link className="form-list-item" to={`/forms/${form.id}`} key={form.id}>
                <span className="form-list-icon">▤</span>
                <span className="form-list-copy"><strong>{form.title}</strong><small>Version {form.version} · {form.fields.length} fields · Created {new Date(form.created_at).toLocaleDateString()}</small></span>
                <span className={`status-pill ${form.superseded ? "superseded" : form.status}`}>{form.superseded ? "Superseded" : form.status === "approved" ? "Published" : "Needs review"}</span>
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
  const { busy: isSubmitting, startGeneration } = useContext(GenerationContext);
  const fileInput = useRef(null);
  const [file, setFile] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const [modelOptions, setModelOptions] = useState({ models: [], default_model: "" });
  const { models: aiModels, default_model: defaultModel } = modelOptions;
  const [selectedModel, setSelectedModel] = useState("");
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState("");
  const [modelLoadAttempt, setModelLoadAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setModelsLoading(true);
    setModelsError("");
    apiRequest("/api/ai/models", { token })
      .then((result) => {
        if (
          !Array.isArray(result.models)
          || result.models.some((model) => typeof model !== "string" || !model)
          || !result.models.includes(result.default_model)
        ) {
          throw new Error("AI service returned an invalid model list.");
        }
        if (!active) return;
        setModelOptions(result);
        setSelectedModel((current) => (
          result.models.includes(current) ? current : result.default_model
        ));
      })
      .catch((requestError) => {
        if (active) {
          setModelOptions({ models: [], default_model: "" });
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

  function handleGenerate() {
    if (!file || !selectedModel || isSubmitting) return;
    setError("");
    void startGeneration(file, selectedModel);
  }

  return (
    <div className="page-content generate-page">
      <div className="generate-heading"><span className="eyebrow">FORM BUILDER</span><h1>Create a new form</h1><p className="muted">Generate a draft for HR review before completing it.</p></div>
      <div className="stepper"><div className="step active"><span>1</span><div><strong>Upload document</strong><small>Add your source DOCX file</small></div></div><span className="step-line" /><div className="step"><span>2</span><div><strong>HR review</strong><small>Approve the generated draft</small></div></div><span className="step-line" /><div className="step"><span>3</span><div><strong>Record response</strong><small>Complete the form as HR</small></div></div></div>
      <section className="upload-card">
        <div className="upload-card-heading"><div><h2>Upload your document</h2><p className="muted">Choose a DOCX form to convert into interactive fields.</p></div><span className="file-format">.DOCX</span></div>
        <div className="model-selector">
          <label htmlFor="ai-model">Generation model</label>
          <select
            id="ai-model"
            value={selectedModel}
            disabled={modelsLoading || !aiModels.length || isSubmitting}
            onChange={(event) => setSelectedModel(event.target.value)}
          >
            {aiModels.length
              ? aiModels.map((model) => (
                <option value={model} key={model}>{model}{model === defaultModel ? " (default)" : ""}</option>
              ))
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
        <div className="upload-footer"><span><span className="info-icon">i</span> Generated forms are private to your HR account.</span><button className="button button-primary" disabled={!file || !selectedModel || modelsLoading || isSubmitting} onClick={handleGenerate}>Generate draft <span>✳</span></button></div>
      </section>
    </div>
  );
}

function readFormValue(field, formData) {
  if (field.type === "checkbox") {
    return field.options?.length ? formData.getAll(field.name) : formData.has(field.name);
  }
  return formData.get(field.name) || "";
}

function FormEntry({ fields, onSubmit, submitLabel, children }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [signature, setSignature] = useState(null);
  const [signatureLoading, setSignatureLoading] = useState(false);
  const [choices, setChoices] = useState({});
  const branchControllers = new Set(fields.map((field) => field.visible_when?.field).filter(Boolean));
  const visibleNames = new Set();
  for (const field of fields) {
    const rule = field.visible_when;
    if (rule) {
      const answer = choices[rule.field];
      const selected = Array.isArray(answer) ? answer : [answer === true ? "true" : answer];
      if (!visibleNames.has(rule.field) || !rule.values.some((value) => selected.includes(value))) continue;
    }
    visibleNames.add(field.name);
  }

  function updateChoice(event) {
    const name = event.target.name;
    if (!branchControllers.has(name)) return;
    const field = fields.find((field) => field.name === name);
    if (!field) return;
    const value = readFormValue(field, new FormData(event.currentTarget));
    setChoices((current) => ({ ...current, [name]: value }));
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (!onSubmit || busy || signatureLoading) return;
    setBusy(true);
    setError("");
    const formData = new FormData(event.currentTarget);
    const responses = {};
    for (const field of fields) {
      if (visibleNames.has(field.name)) responses[field.name] = readFormValue(field, formData);
    }
    try {
      await onSubmit({ responses, signature_png: signature || undefined });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  function renderControl(field, controlsBranch) {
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
    if (field.type === "radio" || (field.type === "checkbox" && field.options?.length)) {
      return (
        <div className={`preview-options${controlsBranch ? " preview-branch-options" : ""}`} role={field.type === "radio" ? "radiogroup" : "group"} aria-labelledby={`${field.name}-label`}>
          {(field.options || []).map((option) => (
            <label key={option} className={controlsBranch ? "preview-branch-option" : undefined}>
              <input type={field.type} name={field.name} value={option} required={field.type === "radio" && field.required} /> {option}
            </label>
          ))}
        </div>
      );
    }
    if (field.type === "checkbox") {
      return <label className="preview-checkbox"><input id={field.name} name={field.name} type="checkbox" value="true" required={field.required} /> Yes</label>;
    }
    const inputType = field.type === "phone" ? "tel" : field.type;
    return <input id={field.name} name={field.name} type={inputType} step={inputType === "number" ? "any" : undefined} placeholder={field.placeholder || ""} required={field.required} />;
  }

  return (
    <form className="preview-form" onSubmit={handleSubmit} onChange={updateChoice}>
      {children}
      {fields.map((field) => {
        const hidden = !visibleNames.has(field.name);
        const controlsBranch = branchControllers.has(field.name);
        const options = field.options || [];
        const inlineToggle = controlsBranch && field.type === "checkbox" && (!options.length || (options.length === 1 && options[0] === field.label));
        const hasOptionGroup = field.type === "radio" || (field.type === "checkbox" && options.length > 0);
        const label = <>{field.label}{field.required && <span className="required-mark"> *</span>}</>;
        return (
          <fieldset className="preview-field" key={field.name} hidden={hidden} disabled={hidden}>
            {inlineToggle ? (
              <label className="preview-branch-option">
                <input type="checkbox" name={field.name} value={options[0] || "true"} required={field.required} /> {label}
              </label>
            ) : (
              <>
                {hasOptionGroup ? <span id={`${field.name}-label`} className="preview-option-label">{label}</span> : <label htmlFor={field.name}>{label}</label>}
                {renderControl(field, controlsBranch)}
              </>
            )}
          </fieldset>
        );
      })}
      {onSubmit && <SignatureField hasSignature={Boolean(signature)} onChange={setSignature} disabled={busy} loading={signatureLoading} onLoadingChange={setSignatureLoading} />}
      {error && <div className="message message-error" role="alert">{error}</div>}
      {submitLabel && <button type="submit" className="button button-primary" disabled={busy || signatureLoading}>{busy ? "Saving…" : submitLabel}</button>}
    </form>
  );
}

function FormDetailPage({ token }) {
  const { formId } = useParams();
  return <FormDetail key={formId} formId={formId} token={token} />;
}

function FormDetail({ formId, token }) {
  const navigate = useNavigate();
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    setForm(null);
    setNotice("");
    setError("");
    apiRequest(`/api/forms/${formId}`, { token })
      .then((formResult) => { if (active) setForm(formResult); })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [formId, token]);

  function saveDraft(payload) {
    return apiRequest(`/api/forms/${formId}/draft`, {
      token,
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  async function publishDraft(revision) {
    const updated = await apiRequest(`/api/forms/${formId}/approve?draft_revision=${revision}`, {
      token,
      method: "POST",
    });
    setForm(updated);
    setNotice(`Version ${updated.version} published. Approved HR users can now open it and email private invitations.`);
  }

  async function createRevision() {
    setBusy(true);
    setError("");
    try {
      const draft = await apiRequest(`/api/forms/${formId}/revisions`, { token, method: "POST" });
      navigate(`/forms/${draft.id}`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitAsHR(payload) {
    const submission = await apiRequest(form.submission_url, {
      token,
      method: "POST",
      body: JSON.stringify(payload),
    });
    setNotice(submission.review?.af_status ? "Your response is awaiting HR and AF approval." : "Your HR response has been saved.");
  }

  if (error && !form) return <div className="page-content"><div className="message message-error" role="alert">{error}</div><Link to="/dashboard" className="text-button">Back to forms</Link></div>;
  if (!form) return <div className="page-content"><p className="muted">Loading form…</p></div>;

  return (
    <div className="page-content generate-page">
      <Link to="/dashboard" className="back-link">← All forms</Link>
      <div className="form-detail-heading">
        <div><span className="eyebrow">VERSION {form.version}</span><h1>{form.title}</h1><p className="muted">{form.description}</p></div>
        <span className={`status-pill ${form.superseded ? "superseded" : form.status}`}>{form.superseded ? "Superseded" : form.status === "approved" ? "Published" : "Draft"}</span>
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {notice && <div className="message message-info" role="status">{notice}</div>}
      {form.status === "approved" && form.reviewer_email && <p className="muted">HR reviewer · {form.reviewer_email}</p>}
      {(form.previous_version_id || form.next_version_id || form.status === "approved") && (
        <div className="template-actions">
          {form.status === "approved" && <Link className="button button-primary" to={`/forms/${form.id}/submissions`}>View submitted responses</Link>}
          {form.published_url && <Link className="button button-outline" to={form.published_url}>Open published form</Link>}
          {form.previous_version_id && <Link className="button button-outline" to={`/forms/${form.previous_version_id}`}>← Version {form.version - 1}</Link>}
          {form.next_version_id && <Link className="button button-outline" to={`/forms/${form.next_version_id}`}>{form.superseded ? `Version ${form.version + 1} →` : "Edit revision draft"}</Link>}
          {form.status === "approved" && !form.next_version_id && <button className="button button-outline" onClick={createRevision} disabled={busy}>{busy ? "Creating draft…" : "Create revision"}</button>}
          {form.published_url && <CopyPublishedFormLink url={form.published_url} />}
        </div>
      )}
      {form.status === "pending_review" && (
        <TemplateEditor key={form.id} form={form} onSave={saveDraft} onPublish={publishDraft} Preview={FormEntry} />
      )}
      {form.status === "approved" && (
        <>
          {form.superseded && <details className="generated-preview template-preview">
            <summary>Preview this version</summary>
            <FormEntry fields={form.fields} />
          </details>}
          {form.submission_url && <section className="generated-preview">
            <div className="generated-preview-heading"><div><span className="eyebrow">HR RESPONSE</span><h2>Complete this form as HR</h2><p>Your answers are saved to this form.</p></div></div>
            <FormEntry fields={form.fields} onSubmit={submitAsHR} submitLabel="Save HR response" />
          </section>}
          <FormInvitations path={`/api/forms/${formId}/email-invitations`} token={token} request={apiRequest} />
        </>
      )}
    </div>
  );
}

function EmailFormInvitationPage() {
  const { token } = useParams();
  return <EmailFormInvitation key={token} token={token} />;
}

function EmailFormInvitation({ token }) {
  const [invitation, setInvitation] = useState(null);
  const [codeRequested, setCodeRequested] = useState(false);
  const [verificationCode, setVerificationCode] = useState("");
  const [sessionToken, setSessionToken] = useState("");
  const [profileRequired, setProfileRequired] = useState(false);
  const [profile, setProfile] = useState({ first_name: "", last_name: "" });
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [review, setReview] = useState(null);
  const path = `/api/public/form-invitations/${token}`;

  useEffect(() => {
    let active = true;
    apiRequest(`/api/public/form-invitations/${token}`)
      .then((result) => { if (active) setInvitation(result); })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [token]);

  async function loadInvitedForm(accessToken) {
    const result = await apiRequest(`/api/public/form-invitations/${token}/form`, { token: accessToken });
    setForm(result);
  }

  async function requestCode(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/api/public/form-invitations/${token}/request-code`, { method: "POST" });
      setCodeRequested(true);
      setNotice("A verification code was sent to the invited email address.");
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
        body: JSON.stringify({ code: verificationCode }),
      });
      setSessionToken(result.session_token);
      setProfileRequired(result.profile_required);
      if (result.submitted) {
        await loadSubmissionStatus(result.session_token);
      } else if (!result.profile_required) {
        await loadInvitedForm(result.session_token);
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveProfile(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/api/public/form-invitations/${token}/profile`, {
        token: sessionToken,
        method: "POST",
        body: JSON.stringify(profile),
      });
      setProfileRequired(false);
      await loadInvitedForm(sessionToken);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitResponse(payload) {
    const result = await apiRequest(form.submission_url, {
      token: sessionToken,
      method: "POST",
      body: JSON.stringify(payload),
    });
    setReview(result.review);
    setSubmitted(true);
  }

  async function loadSubmissionStatus(accessToken) {
    const result = await apiRequest(`/api/public/form-invitations/${token}/submission-status`, { token: accessToken });
    setReview(result.review);
    setSubmitted(true);
    setNotice("");
  }

  function recordInvitedReceipt(receipt) {
    setSessionToken(receipt.session_token);
    setReview(receipt.review);
    setSubmitted(true);
  }

  async function refreshSubmissionStatus() {
    setBusy(true);
    setError("");
    try {
      await loadSubmissionStatus(sessionToken);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="public-form-page">
      <div className="brand"><span className="brand-mark" aria-hidden="true">F</span><span>formcraft</span></div>
      <section className="upload-card public-form-card">
        {!invitation ? !error && <p className="muted">Loading invitation…</p> : submitted ? (
          <>
            <span className="eyebrow">RESPONSE SAVED</span>
            <h1>Thank you</h1>
            <p className="muted">Your response has been submitted successfully.</p>
            {review && <p role="status">{reviewLabels[review.status]}</p>}
            <ApprovalSteps review={review} />
            {review?.status === "pending" && <button className="button button-outline" disabled={busy} onClick={refreshSubmissionStatus}>Refresh status</button>}
          </>
        ) : invitation.verify_after_fill && !invitation.submitted ? (
          <VerifyInvitedResponse path={path} invitation={invitation} request={apiRequest} FormEntry={FormEntry} onComplete={recordInvitedReceipt} />
        ) : form ? (
          <>
            <span className="eyebrow">INVITED FORM</span>
            <h1>{form.title}</h1>
            <p className="muted">{form.description}</p>
            <FormEntry fields={form.fields} onSubmit={submitResponse} submitLabel="Submit response" />
          </>
        ) : profileRequired ? (
          <>
            <span className="eyebrow">RECIPIENT DETAILS</span>
            <h1>{invitation.form_title}</h1>
            <p className="muted">Enter your name to continue to the form.</p>
            <form className="preview-form" onSubmit={saveProfile}>
              <div className="preview-field"><label htmlFor="respondent-first-name">First name</label><input id="respondent-first-name" value={profile.first_name} onChange={(event) => setProfile((current) => ({ ...current, first_name: event.target.value }))} required maxLength={100} /></div>
              <div className="preview-field"><label htmlFor="respondent-last-name">Last name</label><input id="respondent-last-name" value={profile.last_name} onChange={(event) => setProfile((current) => ({ ...current, last_name: event.target.value }))} required maxLength={100} /></div>
              <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Saving…" : "Continue"}</button>
            </form>
          </>
        ) : codeRequested ? (
          <>
            <span className="eyebrow">EMAIL VERIFICATION</span>
            <h1>{invitation.form_title}</h1>
            <p className="muted">Enter the 8-digit code sent to {invitation.recipient_hint}.</p>
            <form className="preview-form" onSubmit={verifyCode}>
              <div className="preview-field"><label htmlFor="invitation-code">Verification code</label><input id="invitation-code" inputMode="numeric" pattern="[0-9]{8}" maxLength={8} autoComplete="one-time-code" value={verificationCode} onChange={(event) => setVerificationCode(event.target.value)} required /></div>
              <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Verifying…" : "Verify email"}</button>
            </form>
          </>
        ) : (
          <>
            <span className="eyebrow">PRIVATE INVITATION</span>
            <h1>{invitation.form_title}</h1>
            <p className="muted">Request a one-time verification code sent to {invitation.recipient_hint} to {invitation.submitted ? "check the status of your response" : "access this form"}.</p>
            <form className="preview-form" onSubmit={requestCode}>
              <button className="button button-primary" type="submit" disabled={busy}>{busy ? "Sending…" : "Send verification code"}</button>
            </form>
          </>
        )}
        {error && <div className="message message-error" role="alert">{error}</div>}
        {notice && <div className="message message-info" role="status">{notice}</div>}
      </section>
    </main>
  );
}

function AccessPage({ title, children }) {
  return (
    <main className="auth-page">
      <section className="auth-panel">
        <Brand />
        <div className="auth-content"><h1>{title}</h1>{children}</div>
        <UserButton />
      </section>
    </main>
  );
}

function workspaceReturn(path) {
  return /^\/(?:reviews|validforms)(?:\/[a-zA-Z0-9-]+)?$|^\/my-submissions$/.test(path) ? path : "";
}

function WorkspaceRoutes() {
  const { getToken, isLoaded, isSignedIn, userId } = useAuth();
  const location = useLocation();
  const [access, setAccess] = useState(null);
  const [checkCount, setCheckCount] = useState(0);
  const getApiToken = useCallback(async () => {
    const token = await getToken();
    if (!token) throw new Error("Your Clerk session has expired. Sign in again.");
    return token;
  }, [getToken]);

  useEffect(() => {
    if (!isLoaded) return;
    if (!isSignedIn) {
      sessionStorage.removeItem(ACTIVE_GENERATION_JOB);
      setAccess(null);
      return;
    }
    let active = true;
    apiRequest("/api/auth/me", { token: getApiToken })
      .then((account) => { if (active) setAccess({ userId, account }); })
      .catch((error) => { if (active) setAccess({ userId, error: error.message }); });
    return () => { active = false; };
  }, [isLoaded, isSignedIn, userId, getApiToken, checkCount]);

  function checkAccess() {
    setAccess(null);
    setCheckCount((count) => count + 1);
  }

  if (!isLoaded || (isSignedIn && (!access || access.userId !== userId))) {
    return <main className="auth-page"><section className="auth-panel">Loading your workspace…</section></main>;
  }
  if (isSignedIn && access.error) {
    return <AccessPage title="Workspace access"><p role="alert">{access.error}</p><button className="button button-primary" onClick={checkAccess}>Try again</button></AccessPage>;
  }

  const account = isSignedIn ? access.account : null;
  const isAdmin = account?.role === "admin";
  const isAF = account?.role === "af";
  const approved = account?.access_status === "approved";
  const home = isAdmin ? "/dashboard" : isAF ? "/reviews" : "/validforms";
  const returnTo = workspaceReturn(new URLSearchParams(location.search).get("returnTo") || "");
  const workspacePath = workspaceReturn(location.pathname);
  const signInPath = workspacePath ? `/sign-in?returnTo=${encodeURIComponent(workspacePath)}` : "/sign-in";
  const loginDestination = approved ? returnTo || home : `/access${location.search}`;
  const pageProps = { token: getApiToken, request: apiRequest };

  function workspacePage(child) {
    if (!account) return <Navigate to={signInPath} replace />;
    if (!approved) return <Navigate to={workspacePath ? `/access?returnTo=${encodeURIComponent(workspacePath)}` : "/access"} replace />;
    return <AppShell account={account}>{child}</AppShell>;
  }

  function adminPage(child) {
    if (!account) return <Navigate to="/admin/login" replace />;
    if (!isAdmin) return <AccessPage title="Administrator access required"><Link className="back-link" to={approved ? home : "/access"}>Return to your workspace</Link></AccessPage>;
    return <AppShell account={account}>{child}</AppShell>;
  }

  const routes = (
    <Routes>
      <Route path="/" element={<Navigate to={account ? approved ? home : "/access" : "/sign-in"} replace />} />
      <Route path="/sign-in/*" element={account ? <Navigate to={loginDestination} replace /> : <AuthPage mode="sign-in" returnTo={returnTo} />} />
      <Route path="/sign-up/*" element={account ? <Navigate to={loginDestination} replace /> : <AuthPage mode="sign-up" returnTo={returnTo} />} />
      <Route path="/admin/login/*" element={account ? <Navigate to="/admin" replace /> : <AuthPage mode="admin" />} />
      <Route path="/access" element={!account ? <Navigate to="/sign-in" replace /> : approved ? <Navigate to={returnTo || home} replace /> : (
        <AccessPage title={account.access_status === "rejected" ? "Workspace access declined" : "Awaiting workspace access"}>
          <p className="muted">{account.access_status === "rejected" ? "Contact your administrator about your access request." : "An administrator needs to approve your account before you can enter the workspace."}</p>
          <button className="button button-outline" onClick={checkAccess}>Check access again</button>
        </AccessPage>
      )} />
      <Route path="/admin" element={adminPage(<AdminAccountsPage {...pageProps} />)} />
      <Route path="/dashboard" element={account && !isAdmin ? <Navigate to={approved ? home : "/access"} replace /> : adminPage(<Dashboard token={getApiToken} />)} />
      <Route path="/generate" element={adminPage(<GeneratePage token={getApiToken} />)} />
      <Route path="/forms/:formId" element={adminPage(<FormDetailPage token={getApiToken} />)} />
      <Route path="/forms/:formId/submissions" element={adminPage(<FormSubmissionsPage {...pageProps} />)} />
      <Route path="/validforms" element={workspacePage(isAF ? <Navigate to={home} replace /> : <ValidFormsPage {...pageProps} />)} />
      <Route path="/validforms/:formId" element={workspacePage(isAF ? <Navigate to={home} replace /> : <PublishedFormPage {...pageProps} FormEntry={FormEntry} canSendInvitations={account?.role === "hr"} />)} />
      <Route path="/my-submissions" element={workspacePage(<MySubmissionsPage {...pageProps} />)} />
      <Route path="/reviews/:submissionId?" element={workspacePage(<SubmissionReviewsPage {...pageProps} />)} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );

  return isAdmin ? (
    <GenerationProvider key={userId} token={getApiToken} request={apiRequest} apiUrl={API_URL}>
      {routes}
    </GenerationProvider>
  ) : routes;
}

export default function App() {
  return (
    <Routes>
      <Route path="/respond/:token" element={<EmailFormInvitationPage />} />
      <Route path="*" element={<WorkspaceRoutes />} />
    </Routes>
  );
}
