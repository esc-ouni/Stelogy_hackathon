import { useLanguage } from "./i18n.jsx";
import React, { useEffect, useRef } from "react";

export const statusLabels = {
  draft: "Draft",
  awaiting_validation: "Awaiting validation",
  validation_refused: "Validation refused",
  awaiting_signature: "Awaiting signature",
  signature_refused: "Signature refused",
  completed: "Fully signed",
  cancelled: "Cancelled",
};

export function Feedback({ error, focus = false }) {
  const { t } = useLanguage();
  const alert = useRef(null);
  useEffect(() => {
    if (error && focus) alert.current?.focus();
  }, [error, focus]);
  return error ? <p ref={alert} tabIndex={focus ? -1 : undefined} role="alert" className="message message-error">{t(error)}</p> : null;
}

export function Action({ children, primary = false, ...props }) {
  return <button type="button" className={`button ${primary ? "button-primary" : "button-outline"}`} {...props}>{children}</button>;
}

export function BooleanSelect({ label, value, onChange }) {
  const { t } = useLanguage();
  return <label className="workflow-input">{label}<select value={String(value ?? "")} onChange={(event) => {
    const next = event.target.value;
    onChange(next === "" ? null : next === "true");
  }}>
    <option value="">{t("Select an answer")}</option><option value="true">{t("Yes")}</option><option value="false">{t("No")}</option>
  </select></label>;
}

export function Input({ label, ...props }) {
  return <label className="workflow-input"><span>{label}</span><input {...props} /></label>;
}

export function AnswerSummary({ document }) {
  const { t } = useLanguage();
  return <dl className="workflow-answers">{document.fields.filter((field) => Object.hasOwn(document.responses, field.name)).map((field) => {
    const value = document.responses[field.name];
    return <React.Fragment key={field.name}><dt>{field.label}</dt><dd>{field.type === "table" && Array.isArray(value) ? <div className="table-scroll"><table><thead><tr><th>{t("Row")}</th>{field.columns.map((col, i) => <th key={i}>{col}</th>)}</tr></thead><tbody>
      {value.map((row, i) => <tr key={i}><th>{field.rows?.[i] || i + 1}</th>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}
    </tbody></table></div> : Array.isArray(value) ? value.join(", ") : typeof value === "boolean" ? t(value ? "Yes" : "No") : String(value ?? "")}</dd></React.Fragment>;
  })}</dl>;
}
