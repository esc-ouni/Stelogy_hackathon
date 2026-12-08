import { useLanguage } from "./i18n.jsx";
import React, { memo, useState } from "react";
import { Action, Input } from "./workflow.jsx";

function AnswerField({ field, value, change, onUpload, busy }) {
  const { t } = useLanguage();
  const { type, options = [], rows: rowLabels = [], columns = [] } = field;
  const label = field.label + (field.required ? " *" : "");
  if (type === "attachment") {
    return <Input label={label + " · " + t("PDF, up to 5 MB")} type="file" accept=".pdf,application/pdf" disabled={!onUpload || busy}
      onChange={(event) => {
        const file = event.target.files[0];
        if (file) onUpload?.(file, field.name);
        event.target.value = "";
      }} />;
  }
  if (type === "table") {
    const blank = () => columns.map(() => "");
    const rows = Array.isArray(value) && value.length ? value : (rowLabels.length ? rowLabels : [""]).map(blank);
    return <fieldset><legend>{label}</legend>
      <div className="table-scroll"><table><thead><tr>{rowLabels.length > 0 && <th>{t("Row")}</th>}{columns.map((column, index) => <th key={index}>{column}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{rowLabels.length > 0 && <th>{rowLabels[i]}</th>}{row.map((cell, j) => <td key={j}>
        <input aria-label={`${rowLabels[i] || i + 1} · ${columns[j]}`} value={cell}
          onChange={(event) => change(rows.map((r, k) => k === i ? r.map((v, n) => n === j ? event.target.value : v) : r))} />
      </td>)}</tr>)}</tbody></table></div>
      {!rowLabels.length && <div className="workflow-actions">
        <Action onClick={() => change([...rows, blank()])}>{t("Add row")}</Action>
        {rows.length > 1 && <Action onClick={() => change(rows.slice(0, -1))}>{t("Remove last row")}</Action>}
      </div>}
    </fieldset>;
  }
  if (type === "textarea") {
    return <label className="workflow-input">{label}<textarea placeholder={field.placeholder || undefined} value={value}
      required={field.required} onChange={(event) => change(event.target.value)} /></label>;
  }
  if (type === "checkbox" && options.length) {
    const selected = Array.isArray(value) ? value : [];
    return <fieldset className="workflow-stack"><legend>{label}</legend>
      {options.map((option, index) => <label key={index}><input type="checkbox" checked={selected.includes(option)}
        onChange={(event) => change(event.target.checked ? [...selected, option] : selected.filter((item) => item !== option))}
      /> {option}</label>)}
    </fieldset>;
  }
  if (type === "radio") {
    return <fieldset className="workflow-stack"><legend>{label}</legend>
      {options.map((option, index) => <label key={index}><input type="radio" name={field.name} value={option}
        checked={value === option} required={field.required} onChange={() => change(option)} /> {option}</label>)}
    </fieldset>;
  }
  if (type === "select" || type === "checkbox") {
    return <label className="workflow-input">{label}
      <select value={String(value)} required={field.required} onChange={(event) => {
        const next = event.target.value;
        change(type === "checkbox" && next ? next === "true" : next);
      }}>
        <option value="">{t("Select an answer")}</option>
        {type === "checkbox" ? <><option value="true">{t("Yes")}</option><option value="false">{t("No")}</option></> : options.map((option, index) => <option key={index}>{option}</option>)}
      </select>
    </label>;
  }
  return <Input label={label} type={type === "phone" ? "tel" : type === "amount" ? "number" : type}
    step={["amount", "number"].includes(type) ? "any" : undefined} placeholder={field.placeholder || undefined}
    value={value} required={field.required} onChange={(event) => change(event.target.value)} />;
}

export default memo(function AnswersForm({
  fields, initial, onSave, onSubmit, onUpload, busy, onEditField, selectedField,
}) {
  const { t } = useLanguage();
  const [edits, setEdits] = useState({});
  const design = Boolean(onEditField);
  const values = Object.fromEntries(fields.map((field) => [
    field.name,
    (design ? undefined : edits[field.name]) ?? initial?.[field.name] ?? field.default_value ?? "",
  ]));
  const visible = [];
  const visibleNames = new Set();
  for (const field of fields) {
    const condition = field.visible_when;
    if (!design && condition) {
      const answer = values[condition.field];
      const matches = Array.isArray(answer) ? answer.includes(condition.equals) : answer === condition.equals;
      if (!visibleNames.has(condition.field) || !matches) continue;
    }
    visible.push(field);
    visibleNames.add(field.name);
  }

  const responses = () => Object.fromEntries(visible.filter((field) => field.type !== "attachment").map((field) => [
    field.name,
    field.type === "checkbox" && field.options?.length && values[field.name] === "" ? [] : values[field.name],
  ]));
  const Wrapper = onSubmit ? "form" : "div";
  return <Wrapper className="workflow-stack" onSubmit={onSubmit ? (event) => {
    event.preventDefault();
    onSubmit(responses());
  } : undefined}>
    {visible.map((field, index) => {
      const control = <AnswerField field={field} value={values[field.name]} onUpload={onUpload} busy={busy}
        change={(next) => setEdits((current) => ({ ...current, [field.name]: next }))} />;
      return <React.Fragment key={field.name}>
        {field.section && field.section !== visible[index - 1]?.section && <h3 className="answer-section">{field.section}</h3>}
        {design ? <div className={`design-field${selectedField === field.name ? " design-field-selected" : ""}`}>
          <fieldset className="design-control" disabled>{control}</fieldset>
          <div className="design-field-actions">
            {field.visible_when && <small className="muted">{t("Conditional")}</small>}
            <Action aria-label={t("Edit {label}", { label: field.label })} aria-pressed={selectedField === field.name}
              onClick={() => onEditField(field.name)}>{t("Edit field")}</Action>
          </div>
        </div> : control}
      </React.Fragment>;
    })}
    {onSave && <div className="workflow-actions">
      <Action disabled={busy} onClick={() => onSave(responses())}>{t("Save draft")}</Action>
      <button className="button button-primary" disabled={busy} type="submit">{t("Submit for validation")}</button>
    </div>}
  </Wrapper>;
});
