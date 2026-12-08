import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { API_URL, apiRequest } from "./api.js";
import { ThemeToggle } from "./theme.jsx";

const fieldTypes = ["text", "textarea", "email", "phone", "number", "date", "select", "checkbox", "radio", "amount", "table", "attachment"];
const emptySigner = { role: "", name: "", email: "" };
const statusLabels = {
  draft: "Draft",
  awaiting_validation: "Awaiting validation",
  validation_refused: "Validation refused",
  awaiting_signature: "Awaiting signature",
  signature_refused: "Signature refused",
  completed: "Fully signed",
  cancelled: "Cancelled",
};

function useRecord(path, token) {
  const [record, setRecord] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setRecord(null);
    setError("");
    apiRequest(path, { token }).then(
      (result) => { if (current) setRecord(result); },
      (failure) => { if (current) setError(failure.message); },
    );
    return () => { current = false; };
  }, [path, token]);
  return { record, setRecord, error, setError };
}

function Feedback({ error }) {
  return error ? <p role="alert" className="message message-error">{error}</p> : null;
}

function Action({ children, primary = false, ...props }) {
  return <button type="button" className={`button ${primary ? "button-primary" : "button-outline"}`} {...props}>{children}</button>;
}

function BooleanSelect({ label, value, onChange }) {
  return <label className="workflow-input">{label}<select value={String(value ?? "")} onChange={(event) => {
    const next = event.target.value;
    onChange(next === "" ? null : next === "true");
  }}>
    <option value="">Select an answer</option><option value="true">Yes</option><option value="false">No</option>
  </select></label>;
}

function Input({ label, ...props }) {
  return <label className="workflow-input"><span>{label}</span><input {...props} /></label>;
}

export function TemplatesPage({ token }) {
  const { record, error, setError } = useRecord("/api/templates", token);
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
    <h1>Templates</h1>
    <Feedback error={error} />
    {!record && !error && <p className="muted">Loading templates…</p>}
    {record?.length === 0 && <p className="muted">No templates are available.</p>}
    <div className="form-list">{record?.map((form) => <article className="form-list-item" key={form.id}>
      <div className="form-list-copy"><strong>{form.title}</strong><small>{form.status === "approved" ? "Published" : "Draft"}{form.version ? ` · Version ${form.version}` : ""}</small></div>
      {form.can_edit && <Link className="button button-outline" to={`/templates/${form.id}`}>Open template</Link>}
      {form.can_request && <Action primary disabled={busy} onClick={() => create(form.id)}>Start request</Action>}
    </article>)}</div>
  </div>;
}

function normalizeField(field) {
  const options = Array.isArray(field.options) ? field.options : field.options.split(",").map((option) => option.trim()).filter(Boolean);
  const defaultValue = field.type === "checkbox" && options.length && typeof field.default_value === "string"
    ? field.default_value.split(",").map((option) => option.trim()).filter(Boolean)
    : field.default_value;
  const labels = (value) => Array.isArray(value) ? value : (value || "").split("\n").map((label) => label.trim()).filter(Boolean);
  return { ...field, options, columns: labels(field.columns), rows: labels(field.rows), default_value: defaultValue };
}

export function TemplateEditor({ token }) {
  const { formId } = useParams();
  const { record: form, setRecord: setForm, error, setError } = useRecord(`/api/templates/${formId}`, token);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState("");
  const navigate = useNavigate();

  function edit(changes) {
    setForm({ ...form, ...changes });
    setDirty(true);
    setConfirmed(false);
    setNotice("");
  }

  function editField(index, changes) {
    edit({ fields: form.fields.map((field, position) => position === index ? { ...field, ...changes } : field) });
  }

  function editSigner(index, changes) {
    edit({ signers: form.signers.map((signer, position) => position === index ? { ...signer, ...changes } : signer) });
  }

  function addField() {
    let number = form.fields.length + 1;
    while (form.fields.some((field) => field.name === `field_${number}`)) number += 1;
    edit({ fields: [...form.fields, { name: `field_${number}`, label: "", type: "text", required: false, requirement_confirmed: false, options: [] }] });
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const payload = {
        ...form,
        managers: String(form.managers).split(",").map((email) => email.trim()).filter(Boolean),
        fields: form.fields.map(normalizeField),
      };
      const updated = await apiRequest(`/api/templates/${formId}`, { token, method: "PUT", body: JSON.stringify(payload) });
      setForm(updated);
      setDirty(false);
      setConfirmed(false);
      setNotice("Draft saved.");
      if (updated.id !== formId) navigate(`/templates/${updated.id}`, { replace: true });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function publish() {
    setBusy(true);
    setError("");
    try {
      setForm(await apiRequest(`/api/templates/${formId}/publish`, { token, method: "POST", body: JSON.stringify({ confirmed, reviewed: form.reviewed }) }));
      setConfirmed(false);
      setNotice("Template published.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="page-content workflow-page">
    <Link to="/templates" className="back-link">← Templates</Link>
    <h1>{form?.status === "approved" ? "Revise published template" : "Review template"}</h1>
    <Feedback error={error} />
    {notice && <p role="status" className="message message-info">{notice}</p>}
    {form && <>
      <form className="upload-card workflow-stack" onSubmit={save}>
        <Input label="Title" value={form.title} required onChange={(e) => edit({ title: e.target.value })} />
        <label className="workflow-input">Description<textarea value={form.description} onChange={(e) => edit({ description: e.target.value })} /></label>
        {form.has_source && <Action onClick={() => downloadFile(`/api/templates/${formId}/source`, token, "source.docx").catch((failure) => setError(failure.message))}>Download original Word document</Action>}
        <h2>Fields</h2>
        {form.fields.map((field, index) => <fieldset className="workflow-stack" key={field.name}>
          <legend>Field {index + 1}</legend>
          {field.source && <small>{field.evidence} · “{field.source}”</small>}
          <Input label="Section" value={field.section || ""} onChange={(e) => editField(index, { section: e.target.value })} />
          <Input label="Label" value={field.label} required onChange={(e) => editField(index, { label: e.target.value })} />
          <label className="workflow-input">Type<select value={field.type} onChange={(e) => editField(index, { type: e.target.value, options: [], default_value: null })}>
            {fieldTypes.map((type) => <option key={type}>{type}</option>)}
          </select></label>
          {["select", "radio", "checkbox"].includes(field.type) && <Input label="Choices, separated by commas" value={field.options} onChange={(e) => editField(index, { options: e.target.value })} />}
          {field.type === "table" && ["columns", "rows"].map((key) => <label key={key} className="workflow-input">
            {key === "columns" ? "Column labels" : "Row labels (leave empty for variable rows)"} · one per line
            <textarea value={Array.isArray(field[key]) ? field[key].join("\n") : field[key] || ""} onChange={(e) => editField(index, { [key]: e.target.value })} />
          </label>)}
          {!field.requirement_confirmed && <small className="muted">{`Suggested requirement · ${field.requirement || "undetermined"} (${field.evidence || "uncertain"})`}</small>}
          <label className="workflow-input">Requiredness<select value={field.requirement_confirmed ? String(field.required) : ""} onChange={(e) => editField(index, { required: e.target.value === "true", requirement_confirmed: Boolean(e.target.value) })}>
            <option value="">Confirm requiredness</option><option value="true">Required</option><option value="false">Optional</option>
          </select></label>
          {!["table", "attachment"].includes(field.type) && (field.type === "checkbox" && !field.options.length ? (
            <BooleanSelect label="Default value" value={field.default_value} onChange={(defaultValue) => editField(index, { default_value: defaultValue })} />
          ) : <Input
            label={field.type === "checkbox" ? "Default choices, separated by commas" : "Default value"}
            value={field.default_value ?? ""}
            onChange={(e) => editField(index, { default_value: e.target.value || null })}
          />)}
          {index > 0 && <>
            <label className="workflow-input">Show only when<select value={field.visible_when?.field || ""} onChange={(e) => editField(index, { visible_when: e.target.value ? { field: e.target.value, equals: "" } : null })}>
              <option value="">Always show</option>
              {form.fields.slice(0, index).filter((prior) => !["table", "attachment"].includes(prior.type)).map((prior) => <option key={prior.name} value={prior.name}>{prior.label}</option>)}
            </select></label>
            {field.visible_when && (() => {
              const source = form.fields.find((item) => item.name === field.visible_when.field);
              const setEquals = (equals) => editField(index, { visible_when: { ...field.visible_when, equals } });
              return source.type === "checkbox" && !source.options.length
                ? <BooleanSelect label="Equals" value={field.visible_when.equals} onChange={(equals) => setEquals(equals ?? "")} />
                : <Input label={source.type === "checkbox" ? "Includes choice" : "Equals"} value={String(field.visible_when.equals)} onChange={(e) => setEquals(e.target.value)} />;
            })()}
          </>}
          <Action onClick={() => edit({ fields: form.fields.filter((item) => item.name !== field.name).map((item) => item.visible_when?.field === field.name ? { ...item, visible_when: null } : item) })}>Remove field</Action>
        </fieldset>)}
        <Action onClick={addField}>Add field</Action>
        <h2>Workflow</h2>
        {form.validator_proposal && <small>Suggested validator · {[form.validator_proposal.role, form.validator_proposal.name, form.validator_proposal.evidence].filter(Boolean).join(" · ")} {form.validator_proposal.source && `“${form.validator_proposal.source}”`}</small>}
        <Input label="Validator email" type="email" value={form.validator_email} onChange={(e) => edit({ validator_email: e.target.value })} />
        <Input label="Authorized HR manager emails, separated by commas" value={form.managers} onChange={(e) => edit({ managers: e.target.value })} />
        <label><input type="checkbox" checked={form.allow_attachments} onChange={(e) => edit({ allow_attachments: e.target.checked })} /> Allow PDF attachments</label>
        {form.signers.map((signer, index) => <fieldset className="workflow-stack" key={index}>
          <legend>Signature step {index + 1}</legend>
          {signer.evidence && <small>Suggested step · {signer.evidence}{signer.source && ` · “${signer.source}”`}</small>}
          <Input label="Role" value={signer.role} onChange={(e) => editSigner(index, { role: e.target.value })} />
          <Input label="Name" value={signer.name} onChange={(e) => editSigner(index, { name: e.target.value })} />
          <Input label="Email" type="email" value={signer.email} onChange={(e) => editSigner(index, { email: e.target.value })} />
          <div className="workflow-actions">
            <Action disabled={!index} onClick={() => {
              const signers = [...form.signers];
              [signers[index - 1], signers[index]] = [signers[index], signers[index - 1]];
              edit({ signers });
            }}>Move up</Action>
            <Action onClick={() => edit({ signers: form.signers.filter((_, position) => position !== index) })}>Remove step</Action>
          </div>
        </fieldset>)}
        <Action onClick={() => edit({ signers: [...form.signers, emptySigner] })}>Add signer</Action>
        <button className="button button-primary" disabled={busy} type="submit">{form.status === "approved" ? "Save as revision draft" : "Save draft"}</button>
      </form>
      <section className="upload-card workflow-stack">
        <h2>Preview</h2>
        <AnswersForm key={form.id} fields={form.fields.map(normalizeField)} />
      </section>
      {form.status === "pending_review" && form.version && <section className="upload-card workflow-stack">
        <label><input type="checkbox" checked={confirmed} disabled={dirty} onChange={(e) => setConfirmed(e.target.checked)} /> I confirm the field types, choices, conditions, requiredness, validator, and ordered signer contacts.</label>
        <Action primary disabled={!confirmed || dirty || busy} onClick={publish}>Publish version</Action>
      </section>}
    </>}
  </div>;
}

function AnswersForm({ fields, initial, onSave, onSubmit, onUpload, busy }) {
  const [edits, setEdits] = useState({});
  const values = Object.fromEntries(fields.map((field) => [
    field.name,
    edits[field.name] ?? initial?.[field.name] ?? field.default_value ?? (field.type === "checkbox" && field.options.length ? [] : ""),
  ]));
  const visible = [];
  const visibleNames = new Set();
  for (const field of fields) {
    const condition = field.visible_when;
    if (condition) {
      const answer = values[condition.field];
      const matches = Array.isArray(answer) ? answer.includes(condition.equals) : answer === condition.equals;
      if (!visibleNames.has(condition.field) || !matches) continue;
    }
    visible.push(field);
    visibleNames.add(field.name);
  }
  const responses = () => Object.fromEntries(visible.filter((field) => field.type !== "attachment").map((field) => [field.name, values[field.name] ?? ""]));
  return <form className="workflow-stack" onSubmit={(event) => {
    event.preventDefault();
    onSubmit?.(responses());
  }}>
    {visible.map((field) => {
      const label = (field.section ? `${field.section} · ` : "") + field.label + (field.required ? " *" : "");
      const value = values[field.name];
      const change = (next) => setEdits((current) => ({ ...current, [field.name]: next }));
      if (field.type === "attachment") return <Input key={field.name} label={label + " · PDF, up to 5 MB"} type="file" accept=".pdf" disabled={!onUpload || busy}
        onChange={(event) => { const file = event.target.files[0]; if (file) onUpload(file, field.name); event.target.value = ""; }} />;
      if (field.type === "table") {
        const blank = () => field.columns.map(() => "");
        const rows = Array.isArray(value) && value.length ? value : (field.rows.length ? field.rows : [""]).map(blank);
        return <fieldset key={field.name}><legend>{label}</legend>
          <div className="table-scroll"><table><thead><tr>{field.rows.length > 0 && <th>Row</th>}{field.columns.map((column, k) => <th key={k}>{column}</th>)}</tr></thead>
          <tbody>{rows.map((row, i) => <tr key={i}>{field.rows.length > 0 && <th>{field.rows[i]}</th>}{row.map((cell, j) => <td key={j}>
            <input aria-label={`${field.rows[i] || i + 1} · ${field.columns[j]}`} value={cell} onChange={(e) => change(rows.map((r, k) => k === i ? r.map((v, n) => n === j ? e.target.value : v) : r))} />
          </td>)}</tr>)}</tbody></table></div>
          {!field.rows.length && <Action onClick={() => change([...rows, blank()])}>Add row</Action>}
        </fieldset>;
      }
      if (field.type === "textarea") return <label className="workflow-input" key={field.name}>{label}<textarea value={value ?? ""} required={field.required} onChange={(e) => change(e.target.value)} /></label>;
      if (field.type === "checkbox" && field.options.length) {
        const selected = Array.isArray(value) ? value : [];
        return <fieldset className="workflow-stack" key={field.name}><legend>{label}</legend>
          {field.options.map((option) => <label key={option}><input type="checkbox" checked={selected.includes(option)} onChange={(e) => change(e.target.checked ? [...selected, option] : selected.filter((item) => item !== option))} /> {option}</label>)}
        </fieldset>;
      }
      if (field.type === "radio" || field.type === "select" || field.type === "checkbox") return <label className="workflow-input" key={field.name}>{label}
        <select value={String(value)} required={field.required} onChange={(e) => change(field.type === "checkbox" && e.target.value ? e.target.value === "true" : e.target.value)}>
          <option value="">Select an answer</option>
          {field.type === "checkbox" ? <><option value="true">Yes</option><option value="false">No</option></> : field.options.map((option) => <option key={option}>{option}</option>)}
        </select>
      </label>;
      return <Input key={field.name} label={label} type={field.type === "phone" ? "tel" : field.type === "amount" ? "number" : field.type} step={["amount", "number"].includes(field.type) ? "any" : undefined} value={value ?? ""} required={field.required} onChange={(e) => change(e.target.value)} />;
    })}
    {onSave && <div className="workflow-actions">
      <Action disabled={busy} onClick={() => onSave(responses())}>Save draft</Action>
      <button className="button button-primary" disabled={busy} type="submit">Submit for validation</button>
    </div>}
  </form>;
}

export function DossiersPage({ token }) {
  const { record, error } = useRecord("/api/dossiers", token);
  return <div className="page-content workflow-page">
    <h1>Dossiers</h1>
    <Feedback error={error} />
    {!record && !error && <p className="muted">Loading dossiers…</p>}
    {record?.length === 0 && <p className="muted">No dossiers are available.</p>}
    <div className="form-list">{record?.map((dossier) => <Link className="form-list-item" key={dossier.id} to={`/dossiers/${dossier.id}`}>
      <div className="form-list-copy"><strong>{dossier.title}</strong><small>{statusLabels[dossier.state]}{dossier.assigned_review ? " · Assigned to you" : ""}</small></div>
    </Link>)}</div>
  </div>;
}

function AnswerSummary({ document }) {
  return <dl className="workflow-answers">{document.fields.filter((field) => Object.hasOwn(document.responses, field.name)).map((field) => {
    const value = document.responses[field.name];
    return <React.Fragment key={field.name}><dt>{field.label}</dt><dd>{field.type === "table" && Array.isArray(value) ? <div className="table-scroll"><table><thead><tr><th>Row</th>{field.columns.map((col, i) => <th key={i}>{col}</th>)}</tr></thead><tbody>
      {value.map((row, i) => <tr key={i}><th>{field.rows?.[i] || i + 1}</th>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}
    </tbody></table></div> : Array.isArray(value) ? value.join(", ") : value === true ? "Yes" : value === false ? "No" : String(value ?? "")}</dd></React.Fragment>;
  })}</dl>;
}

async function downloadFile(path, token, filename) {
  const bearer = typeof token === "function" ? await token() : token;
  const response = await fetch(`${API_URL}${path}`, { headers: { Authorization: `Bearer ${bearer}` } });
  if (!response.ok) throw new Error("The document could not be downloaded.");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function DossierPage({ token }) {
  const { dossierId } = useParams();
  const path = `/api/dossiers/${dossierId}`;
  const { record, setRecord, error, setError } = useRecord(path, token);
  const [busy, setBusy] = useState(false);

  async function perform(task) {
    setBusy(true);
    setError("");
    try {
      await task();
      setRecord(await apiRequest(path, { token }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  function save(responses, submit) {
    return perform(async () => {
      await apiRequest(submit ? `${path}/submit` : path, {
        token, method: submit ? "POST" : "PUT", body: JSON.stringify({ responses }),
      });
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

  return <div className="page-content workflow-page">
    <Link className="back-link" to="/dossiers">← Dossiers</Link>
    <Feedback error={error} />
    {record && <>
      <h1>{record.title}</h1>
      <p className="muted">{statusLabels[record.state]} · Version {record.version}</p>
      <section className="upload-card workflow-stack">
        <h2>Responses</h2>
        {record.description && <p>{record.description}</p>}
        {record.can_edit ? <AnswersForm key={record.id} fields={record.fields} initial={record.responses} onUpload={upload} busy={busy} onSave={(answers) => save(answers, false)} onSubmit={(answers) => save(answers, true)} /> : <AnswerSummary document={record.snapshot || record} />}
      </section>
      {(record.attachments.length > 0 || (record.can_edit && record.allow_attachments)) && <section className="upload-card workflow-stack">
        <h2>Attachments</h2>
        {record.attachments.map((file) => <div className="workflow-actions" key={file.id}>
          <Action disabled={busy} onClick={() => downloadFile(`${path}/attachments/${file.id}`, token, file.filename).catch((failure) => setError(failure.message))}>{record.fields.find((field) => field.name === file.field_name)?.label} {file.filename}</Action>
          {record.can_edit && <Action disabled={busy} onClick={() => perform(() => apiRequest(`${path}/attachments/${file.id}`, { token, method: "DELETE" }))}>Remove</Action>}
        </div>)}
        {record.can_edit && record.allow_attachments && <Input label="Add a PDF attachment (up to 5 MB)" type="file" accept=".pdf,application/pdf" disabled={busy} onChange={(event) => {
          const file = event.target.files[0];
          if (!file) return;
          upload(file);
          event.target.value = "";
        }} />}
      </section>}
      {(record.can_review || record.can_resend || record.can_cancel) && <section className="upload-card workflow-stack">
        <h2>Actions</h2>
        <div className="workflow-actions">
          {record.can_review && <>
            <Action primary disabled={busy} onClick={() => action("validate", { action: "approve" })}>Approve and start signatures</Action>
            <Action disabled={busy} onClick={() => action("validate", { action: "refuse" })}>Refuse validation</Action>
          </>}
          {record.can_resend && <Action disabled={busy} onClick={() => action("resend")}>Resend notification</Action>}
          {record.can_cancel && <Action disabled={busy} onClick={() => action("cancel")}>Cancel dossier</Action>}
        </div>
      </section>}
      {record.state === "completed" && <div className="workflow-actions">
        <Action onClick={() => downloadFile(`${path}/pdf`, token, "dossier.pdf").catch((failure) => setError(failure.message))}>Download signed PDF</Action>
      </div>}
      {record.steps.length > 0 && <section className="upload-card workflow-stack">
        <h2>Signature steps</h2>
        <ol>{record.steps.map((step, index) => <li key={index}>{step.role} · {step.name} · {step.decision || (index === record.active_step ? "Active" : "Pending")}{step.decided_at && ` · ${new Date(step.decided_at).toLocaleString()}`}</li>)}</ol>
      </section>}
      {record.history.length > 0 && <section className="upload-card workflow-stack">
        <h2>History</h2>
        <ul>{record.history.map((item, index) => <li key={index}>{new Date(item.at).toLocaleString()} · {item.action.replaceAll("_", " ")} · {item.actor}{item.detail && ` · ${item.detail}`}</li>)}</ul>
      </section>}
    </>}
  </div>;
}

export function SignaturePage() {
  const [token] = useState(() => window.location.hash.slice(1));
  const path = "/api/public/signature";
  const { record, error, setError } = useRecord(path, token);
  const [busy, setBusy] = useState(false);
  const [decision, setDecision] = useState("");
  const [reason, setReason] = useState("");

  async function decide(action) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(path, { token, method: "POST", body: JSON.stringify({ action, reason: action === "refuse" ? reason : "" }) });
      setDecision(action === "sign" ? "Signature recorded." : "Refusal recorded.");
      window.history.replaceState(null, "", window.location.pathname);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <main className="public-form-page workflow-page">
    <div className="public-form-header"><strong>formcraft</strong><ThemeToggle /></div>
    <section className="upload-card workflow-stack">
      <Feedback error={error} />
      {decision ? <p role="status">{decision}</p> : record ? <>
        <h1>{record.title}</h1>
        <p>{record.name} · {record.role}</p>
        <p className="muted">Review these answers before deciding. Signing records your decision and advances the workflow. Refusing stops the workflow.</p>
        <AnswerSummary document={record} />
        {record.attachments.map((file) => <Action key={file.id} onClick={() => downloadFile(`${path}/attachments/${file.id}`, token, file.filename).catch((failure) => setError(failure.message))}>{record.fields.find((field) => field.name === file.field_name)?.label} {file.filename}</Action>)}
        <Input label="Reason if refusing (optional)" maxLength={800} value={reason} onChange={(e) => setReason(e.target.value)} />
        <div className="workflow-actions">
          <Action primary disabled={busy} onClick={() => decide("sign")}>Signer</Action>
          <Action disabled={busy} onClick={() => decide("refuse")}>Refuser</Action>
        </div>
      </> : !error && <p role="status">Loading signature request…</p>}
    </section>
  </main>;
}
