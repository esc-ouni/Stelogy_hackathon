import { useLanguage } from "./i18n.jsx";
import React, { useDeferredValue, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { apiRequest, downloadFile } from "./api.js";
import AnswersForm from "./AnswersForm.jsx";
import RoleField from "./RoleField.jsx";
import { useRecord } from "./useRecord.js";
import { Action, BooleanSelect, Feedback, Input } from "./workflow.jsx";

const fieldTypes = {
  text: "Short text", textarea: "Long text", email: "Email", phone: "Phone", number: "Number", date: "Date",
  select: "Single choice dropdown", radio: "Single choice buttons", checkbox: "Yes/No or multiple choice",
  amount: "Amount", table: "Response table", attachment: "PDF attachment",
};
const choiceTypes = ["select", "radio", "checkbox"];
const emptySigner = { role: "", name: "", email: "" };

function labels(value) {
  if (Array.isArray(value)) return value;
  return typeof value === "string" ? value.split("\n").map((label) => label.trim()).filter(Boolean) : [];
}

function normalizeField(field) {
  const options = labels(field.options);
  const defaultValue = field.type === "checkbox" && options.length && typeof field.default_value === "string"
    ? labels(field.default_value)
    : field.default_value;
  return { ...field, options, columns: labels(field.columns), rows: labels(field.rows), default_value: defaultValue };
}

function Evidence({ label, item }) {
  const { t } = useLanguage();
  if (!item) return null;
  return <small className="muted">{label} · {t(item.evidence || "uncertain")}{item.source && <> · <q>{item.source}</q></>}</small>;
}

function ChoiceValue({ label, field, value, onChange }) {
  const { t } = useLanguage();
  const options = labels(field.options);
  if (field.type === "checkbox" && !options.length) {
    return <BooleanSelect label={label} value={value} onChange={onChange} />;
  }
  if (!choiceTypes.includes(field.type) || !options.length) {
    return <Input label={label} value={value ?? ""} onChange={(event) => onChange(event.target.value)} />;
  }
  return <label className="workflow-input">{label}<select value={value ?? ""} onChange={(event) => onChange(event.target.value)}>
    <option value="">{t("Select a value")}</option>
    {value && !options.includes(value) && <option value={value} disabled>{t("{value} (review this value)", { value })}</option>}
    {options.map((option, index) => <option key={index}>{option}</option>)}
  </select></label>;
}

function SourcePreview({ path, token }) {
  const { t } = useLanguage();
  const [opened, setOpened] = useState(false);
  const { record, error, reload } = useRecord(opened ? path : null, token);
  return <details className="upload-card source-preview" onToggle={(event) => { if (event.currentTarget.open) setOpened(true); }}>
    <summary>{t("Extracted Word source")}</summary>
    {opened && <>
      <Feedback error={error} />
      {error && <Action onClick={reload}>{t("Try again")}</Action>}
      {!record && !error && <p className="muted" role="status">{t("Loading source…")}</p>}
      {record && <pre tabIndex={0}>{record.text}</pre>}
    </>}
  </details>;
}

export default function TemplateEditor({ token }) {
  const { formId } = useParams();
  return <TemplateEditorForm key={formId} formId={formId} token={token} />;
}

function TemplateEditorForm({ formId, token }) {
  const { t } = useLanguage();
  const { record: form, setRecord: setForm, error, setError } = useRecord(`/api/templates/${formId}`, token);
  const previewFields = useDeferredValue(form?.fields);
  const preview = useMemo(() => previewFields?.map(normalizeField), [previewFields]);
  const [previewKey, setPreviewKey] = useState(0);
  const [testing, setTesting] = useState(false);
  const [selectedField, setSelectedField] = useState("");
  const settings = useRef(null);
  const selectedIndex = form?.fields.findIndex((field) => field.name === selectedField) ?? -1;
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

  function move(key, index, offset) {
    const items = [...form[key]];
    const target = index + offset;
    [items[index], items[target]] = [items[target], items[index]];
    edit({ [key]: items });
  }

  function selectField(name) {
    setSelectedField(name);
    requestAnimationFrame(() => settings.current?.focus());
  }

  function addField() {
    let number = form.fields.length + 1;
    while (form.fields.some((field) => field.name === `field_${number}`)) number += 1;
    const name = `field_${number}`;
    edit({ fields: [...form.fields, { name, label: t("Untitled field"), type: "text", required: false, requirement_confirmed: false, options: [] }] });
    selectField(name);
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
    <Link to="/templates" className="back-link">{t("← Templates")}</Link>
    <h1>{t(form?.status === "approved" ? "Revise published template" : "Review template")}</h1>
    <Feedback error={error} focus />
    {!form && !error && <p className="muted" role="status">{t("Loading template…")}</p>}
    {notice && <p role="status" className="message message-info">{t(notice)}</p>}
    {form && <>
      <form className="workflow-stack" onSubmit={save} noValidate>
        <fieldset className="workflow-stack template-editor-controls" disabled={busy}>
          <div className="template-toolbar">
            <div className="workflow-actions" role="group" aria-label={t("Form view")}>
              <Action aria-pressed={!testing} primary={!testing} onClick={() => setTesting(false)}>{t("Edit form")}</Action>
              <Action aria-pressed={testing} primary={testing} onClick={() => setTesting(true)}>{t("Test form")}</Action>
            </div>
            <button className="button button-primary" type="submit">{t(form.status === "approved" ? "Save as revision draft" : "Save draft")}</button>
          </div>
          <div className="template-review-layout">
            <section className="upload-card workflow-stack" aria-label={t(testing ? "Form preview" : "Visual form editor")}
              onKeyDown={(event) => {
                if (testing && event.key === "Enter" && event.target instanceof HTMLInputElement) event.preventDefault();
              }}>
              {testing ? <>
                <h2>{t("Preview")}</h2>
                <h3 className="template-form-title">{form.title}</h3>
                {form.description && <p>{form.description}</p>}
                {preview?.length > 0 && <Action onClick={() => setPreviewKey((key) => key + 1)}>{t("Reset preview answers")}</Action>}
              </> : <>
                <Input label={t("Title")} value={form.title} required onChange={(e) => edit({ title: e.target.value })} />
                <label className="workflow-input">{t("Description")}<textarea value={form.description} onChange={(e) => edit({ description: e.target.value })} /></label>
                <h2>{t("Form fields")}</h2>
              </>}
              {preview?.length > 0 ? <AnswersForm key={previewKey} fields={preview}
                onEditField={testing ? undefined : selectField} selectedField={selectedField} />
                : <p className="muted">{t("Add fields to build the form.")}</p>}
              {!testing && <Action onClick={addField}>{t("Add field")}</Action>}
            </section>
            <aside className="template-review-reference" aria-label={t("Field settings and Word source")}>
              {!testing && <section className="upload-card workflow-stack" ref={settings} tabIndex={-1} aria-label={t("Field settings")}>
                <h2>{t("Field settings")}</h2>
                {selectedIndex < 0 ? <p className="muted">{t("Choose Edit field on the form to change its settings.")}</p>
                  : <TemplateFieldEditor key={selectedField}
                    field={form.fields[selectedIndex]} index={selectedIndex} fields={form.fields}
                    onEdit={(changes) => editField(selectedIndex, changes)}
                    onMove={(offset) => move("fields", selectedIndex, offset)}
                    onRemove={() => {
                      edit({ fields: form.fields.filter((field) => field.name !== selectedField).map(
                        (field) => field.visible_when?.field === selectedField ? { ...field, visible_when: null } : field,
                      ) });
                      setSelectedField("");
                    }}
                  />}
              </section>}
              {form.has_source && <>
                <SourcePreview path={`/api/templates/${formId}/source-text`} token={token} />
                <Action onClick={() => downloadFile(`/api/templates/${formId}/source`, token, "source.docx").catch((failure) => setError(failure.message))}>{t("Download original Word document")}</Action>
              </>}
            </aside>
          </div>
          <section className="upload-card workflow-stack" aria-label={t("Approval and signing setup")}>
            <h2>{t("Approval before signing")}</h2>
            {form.validator_proposal && <small>{t("Suggested validator")} · {[t(form.validator_proposal.role), form.validator_proposal.name, t(form.validator_proposal.evidence)].filter(Boolean).join(" · ")} {form.validator_proposal.source && `“${form.validator_proposal.source}”`}</small>}
            <RoleField label={t("Validator role")} value={form.validator_role || ""} onChange={(role) => edit({ validator_role: role })} />
            <Input label={t("Validator name")} maxLength={100} value={form.validator_name || ""} onChange={(e) => edit({ validator_name: e.target.value })} />
            <Input label={t("Validator email")} type="email" value={form.validator_email} onChange={(e) => edit({ validator_email: e.target.value })} />
            <Input label={t("Authorized HR manager emails, separated by commas")} value={form.managers} onChange={(e) => edit({ managers: e.target.value })} />
            <label><input type="checkbox" checked={form.allow_attachments} onChange={(e) => edit({ allow_attachments: e.target.checked })} /> {t("Allow additional PDFs beyond the attachment fields")}</label>
            <h2>{t("Ordered signature steps")}</h2>
            {form.signers.map((signer, index) => <fieldset className="workflow-stack" key={index}>
              <legend>{t("Signature step {number}", { number: index + 1 })}</legend>
              {signer.evidence && <Evidence label={t("Suggested signer")} item={signer} />}
              {signer.evidence && <Evidence label={t("Suggested order")} item={signer.order_evidence || { evidence: "uncertain" }} />}
              <RoleField label={t("Signer role")} value={signer.role} onChange={(role) => editSigner(index, { role })} />
              <Input label={t("Name")} value={signer.name} onChange={(e) => editSigner(index, { name: e.target.value })} />
              <Input label={t("Email")} type="email" value={signer.email} onChange={(e) => editSigner(index, { email: e.target.value })} />
              <div className="workflow-actions">
                <Action disabled={!index} onClick={() => move("signers", index, -1)}>{t("Move signer up")}</Action>
                <Action disabled={index === form.signers.length - 1} onClick={() => move("signers", index, 1)}>{t("Move signer down")}</Action>
                <Action onClick={() => edit({ signers: form.signers.filter((_, position) => position !== index) })}>{t("Remove step")}</Action>
              </div>
            </fieldset>)}
            <Action onClick={() => edit({ signers: [...form.signers, emptySigner] })}>{t("Add signer")}</Action>
          </section>
        </fieldset>
      </form>
      {form.status === "pending_review" && form.version && <section className="upload-card workflow-stack">
        <label><input type="checkbox" checked={confirmed} disabled={dirty} onChange={(e) => setConfirmed(e.target.checked)} /> {t("I confirm the field types, choices, conditions, requiredness, validator, and ordered signer contacts.")}</label>
        <Action primary disabled={!confirmed || dirty || busy} onClick={publish}>{t("Publish version")}</Action>
      </section>}
    </>}
  </div>;
}

function TemplateFieldEditor({ field, fields, index, onEdit, onMove, onRemove }) {
  const { t } = useLanguage();
  const options = labels(field.options);
  const multiple = field.type === "checkbox" && options.length > 0;
  const controllers = fields.slice(0, index).filter((prior) => !["table", "attachment"].includes(prior.type));
  const controller = controllers.find((prior) => prior.name === field.visible_when?.field);
  const lines = (value) => Array.isArray(value) ? value.join("\n") : value || "";
  const choiceMode = field.choice_mode_confirmed ? (multiple ? "multiple" : "single") : "";
  const requirement = field.requirement === "undetermined" || !field.requirement ? "unknown" : field.requirement;

  function selectType(type) {
    onEdit({ type, options: choiceTypes.includes(type) ? field.options : [], default_value: null, choice_mode_confirmed: false });
  }

  function confirmChoice(mode) {
    const type = mode === "multiple" ? "checkbox" : mode === "single" && multiple ? "select" : field.type;
    onEdit({ type, choice_mode_confirmed: Boolean(mode), default_value: type === field.type ? field.default_value : null });
  }

  function editOptions(value) {
    const hasOptions = labels(value).length > 0;
    onEdit({
      options: value,
      choice_mode_confirmed: field.choice_mode_confirmed && hasOptions,
      default_value: field.type === "checkbox" && hasOptions !== multiple ? null : field.default_value,
    });
  }

  return <fieldset className="workflow-stack">
    <legend>{t("Field {number}", { number: index + 1 })}</legend>
    {field.source && <Evidence label={t("Source")} item={field} />}
    <Input label={t("Section")} value={field.section || ""} onChange={(e) => onEdit({ section: e.target.value })} />
    <Input label={t("Label")} value={field.label} required onChange={(e) => onEdit({ label: e.target.value })} />
    <label className="workflow-input">{t("Type")}<select value={field.type} onChange={(e) => selectType(e.target.value)}>
      {Object.entries(fieldTypes).map(([type, label]) => <option key={type} value={type}>{t(label)}</option>)}
    </select></label>
    {choiceTypes.includes(field.type) && <>
      <label className="workflow-input">{t(field.type === "checkbox" ? "Choices, one per line (leave empty for Yes/No)" : "Choices, one per line")}
        <textarea value={lines(field.options)} onChange={(e) => editOptions(e.target.value)} />
      </label>
      {options.length > 0 && <>
        <Evidence label={t("Suggested choice rule")} item={field.choice_evidence || { evidence: "uncertain" }} />
        <label className="workflow-input">{t("Choice mode")}<select value={choiceMode} onChange={(e) => confirmChoice(e.target.value)}>
          <option value="">{t("Confirm choice mode")}</option><option value="single">{t("One choice")}</option><option value="multiple">{t("Multiple choices")}</option>
        </select></label>
      </>}
    </>}
    {field.type === "table" && ["columns", "rows"].map((key) => <label key={key} className="workflow-input">
      {t(key === "columns" ? "Column labels, one per line" : "Row labels, one per line (leave empty for variable rows)")}
      <textarea value={lines(field[key])} onChange={(e) => onEdit({ [key]: e.target.value })} />
    </label>)}
    <Evidence label={t("Suggested requirement · {requirement}", { requirement: t(requirement) })} item={field.requirement_evidence || { evidence: field.evidence }} />
    <label className="workflow-input">{t("Requiredness")}<select value={field.requirement_confirmed ? String(field.required) : ""} onChange={(e) => onEdit({
      required: e.target.value === "true", requirement_confirmed: Boolean(e.target.value),
    })}>
      <option value="">{t("Confirm requiredness")}</option><option value="true">{t("Required when shown")}</option><option value="false">{t("Optional")}</option>
    </select></label>
    {multiple && <fieldset className="workflow-stack"><legend>{t("Preset choices")}</legend>
      {options.map((option, position) => <label key={position}><input type="checkbox"
        checked={labels(field.default_value).includes(option)}
        onChange={(e) => {
          const current = labels(field.default_value);
          onEdit({ default_value: e.target.checked ? [...current, option] : current.filter((value) => value !== option) });
        }}
      /> {option}</label>)}
    </fieldset>}
    {!multiple && !["table", "attachment"].includes(field.type) && <ChoiceValue label={t("Default value")} field={field} value={field.default_value}
      onChange={(value) => onEdit({ default_value: value === "" ? null : value })} />}
    {(controllers.length > 0 || field.visible_when) && <>
      <Evidence label={t("Suggested condition")} item={field.visibility_evidence} />
      <label className="workflow-input">{t("Show only when")}<select value={field.visible_when?.field || ""} onChange={(e) => onEdit({
        visible_when: e.target.value ? { field: e.target.value, equals: "" } : null,
      })}>
        <option value="">{t("Always show")}</option>
        {field.visible_when && !controller && <option value={field.visible_when.field} disabled>{t("Choose an earlier answer field")}</option>}
        {controllers.map((prior) => <option key={prior.name} value={prior.name}>{prior.label}</option>)}
      </select></label>
      {controller && <ChoiceValue label={t(controller.type === "checkbox" && labels(controller.options).length ? "Includes choice" : "Equals")}
        field={controller} value={field.visible_when.equals}
        onChange={(value) => onEdit({ visible_when: { ...field.visible_when, equals: value ?? "" } })} />}
    </>}
    <div className="workflow-actions">
      <Action disabled={!index} onClick={() => onMove(-1)}>{t("Move field up")}</Action>
      <Action disabled={index === fields.length - 1} onClick={() => onMove(1)}>{t("Move field down")}</Action>
      <Action onClick={onRemove}>{t("Remove field")}</Action>
    </div>
  </fieldset>;
}
