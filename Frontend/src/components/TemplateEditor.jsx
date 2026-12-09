import React, { useRef, useState } from "react";

const fieldTypes = {
  text: "Short text",
  textarea: "Long text",
  email: "Email",
  phone: "Phone",
  number: "Number",
  date: "Date",
  select: "Dropdown · one choice",
  radio: "Radio buttons · one choice",
  checkbox: "Checkboxes · multiple choices",
};

const choiceTypes = new Set(["select", "radio", "checkbox"]);

function visibilityChoices(field) {
  return field.options.length || field.type !== "checkbox" ? field.options : ["true"];
}

function visibilityControllers(fields, index) {
  return fields.slice(0, index).filter((field) => choiceTypes.has(field.type) && visibilityChoices(field).length);
}

function editableDraft(form) {
  return {
    title: form.title,
    description: form.description,
    reviewerEmail: form.reviewer_email || "",
    fields: form.fields.map((field) => ({ ...field, choiceLines: field.options.join("\n") })),
  };
}

export default function TemplateEditor({ form, onSave, onPublish, Preview }) {
  const [draft, setDraft] = useState(() => editableDraft(form));
  const [revision, setRevision] = useState(form.draft_revision);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fieldNumber = useRef(0);
  const usedNames = useRef(new Set(form.fields.map((field) => field.name)));

  const fields = draft.fields.map(({ choiceLines, ...field }) => ({
    ...field,
    required: field.required_status === "required",
    options: choiceTypes.has(field.type)
      ? choiceLines.split("\n").map((line) => line.trim()).filter(Boolean)
      : [],
  }));
  const unresolved = fields.filter((field) => field.required_status === "undetermined");

  function updateField(name, updates) {
    setDraft((current) => ({
      ...current,
      fields: current.fields.map((field) => field.name === name ? { ...field, ...updates } : field),
    }));
  }

  function setUnresolvedRequirement(requiredStatus) {
    setDraft((current) => ({
      ...current,
      fields: current.fields.map((field) => field.required_status === "undetermined"
        ? { ...field, required_status: requiredStatus }
        : field),
    }));
    setError("");
    setNotice("");
  }

  function addField() {
    let name;
    do {
      fieldNumber.current += 1;
      name = `field_${fieldNumber.current}`;
    } while (usedNames.current.has(name));
    usedNames.current.add(name);
    setDraft((current) => ({
      ...current,
      fields: [...current.fields, {
        name, label: "", type: "text", required_status: "undetermined", choiceLines: "",
      }],
    }));
  }

  async function save(event) {
    event.preventDefault();
    const publish = event.nativeEvent.submitter?.value === "publish";
    setError("");
    setNotice("");
    const invalidVisibility = fields.find((field, index) => {
      const rule = field.visible_when;
      if (!rule) return false;
      const controller = visibilityControllers(fields, index).find((candidate) => candidate.name === rule.field);
      return !controller || !rule.values.length || rule.values.some((value) => !visibilityChoices(controller).includes(value));
    });
    if (invalidVisibility) {
      setError(`Choose valid visibility options for ${invalidVisibility.label || "the new field"}.`);
      document.getElementById(`visibility-${invalidVisibility.name}`)?.focus();
      return;
    }
    if (publish && unresolved.length) {
      setError("Choose Required or Optional for each unresolved field before publishing.");
      document.getElementById(`requirement-${unresolved[0].name}`)?.focus();
      return;
    }
    if (publish && !fields.length) {
      setError("Add at least one field before publishing.");
      return;
    }
    if (publish && !draft.reviewerEmail.trim()) {
      setError("Choose an HR reviewer email before publishing.");
      document.getElementById("template-reviewer")?.focus();
      return;
    }
    setBusy(publish ? "publish" : "save");
    try {
      const saved = await onSave({
        title: draft.title,
        description: draft.description,
        reviewer_email: draft.reviewerEmail.trim() || null,
        fields,
        draft_revision: revision,
      });
      setRevision(saved.draft_revision);
      setDraft(editableDraft(saved));
      if (publish) {
        await onPublish(saved.draft_revision);
      } else {
        setNotice("Draft saved.");
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <section className="upload-card template-editor">
        <h2>Edit template</h2>
        <form onSubmit={save}>
          <fieldset className="template-editor-fields" disabled={Boolean(busy)}>
            <label>Title<input required maxLength={300} value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
            <label>Description<textarea rows={2} maxLength={2000} value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
            <label>
              HR reviewer email
              <input id="template-reviewer" type="email" maxLength={320} value={draft.reviewerEmail} aria-describedby="template-reviewer-help" onChange={(event) => setDraft({ ...draft, reviewerEmail: event.target.value })} />
              <small id="template-reviewer-help" className="muted">Use the HR reviewer’s work email. Submissions also go to the Administratif et Financier review queue.</small>
            </label>
            {unresolved.length > 0 && (
              <div className="template-requirements">
                <p role="status">{unresolved.length === 1 ? "1 field needs" : `${unresolved.length} fields need`} a decision before publishing.</p>
                <div className="template-requirement-actions">
                  <button type="button" className="button button-outline" onClick={() => setUnresolvedRequirement("optional")}>Set unresolved fields to optional</button>
                  <button type="button" className="button button-outline" onClick={() => setUnresolvedRequirement("required")}>Set unresolved fields to required</button>
                </div>
              </div>
            )}
            {draft.fields.map((field, index) => {
              const controllers = visibilityControllers(fields, index);
              const rule = field.visible_when;
              const controller = controllers.find((candidate) => candidate.name === rule?.field);
              const options = controller ? visibilityChoices(controller) : [];
              return (
                <fieldset className="template-field" key={field.name}>
                  <legend>{field.label || `New field ${index + 1}`}</legend>
                  <label>Label<input required maxLength={300} value={field.label} onChange={(event) => updateField(field.name, { label: event.target.value })} /></label>
                  <label>Type<select value={field.type} onChange={(event) => updateField(field.name, { type: event.target.value })}>
                    {Object.entries(fieldTypes).map(([type, label]) => <option value={type} key={type}>{label}</option>)}
                  </select></label>
                  <label>Requirement<select id={`requirement-${field.name}`} data-unresolved={field.required_status === "undetermined" || undefined} value={field.required_status} onChange={(event) => updateField(field.name, { required_status: event.target.value })}>
                    <option value="undetermined">Needs a decision</option>
                    <option value="required">Required</option>
                    <option value="optional">Optional</option>
                  </select></label>
                  {choiceTypes.has(field.type) ? (
                    <label className="template-field-wide">Choices (one per line)
                      <textarea rows={3} value={field.choiceLines} onChange={(event) => updateField(field.name, { choiceLines: event.target.value })} />
                    </label>
                  ) : (
                    <label className="template-field-wide">Placeholder
                      <input value={field.placeholder || ""} onChange={(event) => updateField(field.name, { placeholder: event.target.value })} />
                    </label>
                  )}
                  {(controllers.length > 0 || rule) && (
                    <label className="template-field-wide">Show field
                      <select id={`visibility-${field.name}`} value={rule?.field || ""} onChange={(event) => updateField(field.name, {
                        visible_when: event.target.value ? { field: event.target.value, values: [] } : null,
                      })}>
                        <option value="">Always</option>
                        {rule && !controller && <option value={rule.field} disabled>Unavailable choice field</option>}
                        {controllers.map((candidate) => <option value={candidate.name} key={candidate.name}>Based on {candidate.label}</option>)}
                      </select>
                    </label>
                  )}
                  {controller && (
                    <fieldset className="template-field-wide template-visibility-values">
                      <legend>Show when any of these are selected</legend>
                      {[...new Set(options)].map((option) => (
                        <label key={option}>
                          <input type="checkbox" checked={rule.values.includes(option)} onChange={(event) => {
                            const values = rule.values.filter((value) => value !== option && options.includes(value));
                            if (event.target.checked) values.push(option);
                            updateField(field.name, { visible_when: { ...rule, values } });
                          }} />
                          {controller.options.length ? option : "Checked"}
                        </label>
                      ))}
                    </fieldset>
                  )}
                  {field.requirement_basis && (
                    <p className="template-field-wide muted">AI source assessment · {field.requirement_basis}
                      {field.requirement_source && <q>{field.requirement_source}</q>}
                    </p>
                  )}
                  <button className="text-button" type="button" aria-label={`Remove ${field.label || "new field"}`} onClick={() => setDraft({ ...draft, fields: draft.fields.filter((item) => item.name !== field.name) })}>Remove field</button>
                </fieldset>
              );
            })}
            <button type="button" className="button button-outline" onClick={addField}>Add field</button>
          </fieldset>
          {error && <div className="message message-error" role="alert">{error}</div>}
          {notice && <div className="message message-info" role="status">{notice}</div>}
          <div className="template-actions">
            <button className="button button-outline" type="submit" value="save" disabled={Boolean(busy)}>{busy === "save" ? "Saving…" : "Save draft"}</button>
            <button className="button button-primary" type="submit" value="publish" disabled={Boolean(busy)}>{busy === "publish" ? "Publishing…" : "Publish version"}</button>
          </div>
        </form>
      </section>
      <details className="generated-preview template-preview">
        <summary>Preview the form</summary>
        <h2>{draft.title}</h2>
        {draft.description && <p className="muted">{draft.description}</p>}
        {fields.length ? <Preview fields={fields} /> : <p className="muted">Add a field to preview it.</p>}
      </details>
    </>
  );
}
