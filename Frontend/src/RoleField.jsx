import { useLanguage } from "./i18n.jsx";
import React, { useId, useState } from "react";
import { roleLabels } from "./roles.js";
import { Input } from "./workflow.jsx";

const roles = Object.entries(roleLabels);

export default function RoleField({ label, value = "", onChange }) {
  const { t } = useLanguage();
  const id = useId();
  const [custom, setCustom] = useState(false);
  const platformRole = roles.find(([, name]) => name === value)?.[0];
  const showCustom = custom || Boolean(value && !platformRole);

  function choose(event) {
    const role = event.target.value;
    setCustom(role === "custom");
    onChange(roleLabels[role] ?? "");
  }

  return <>
    <div className="workflow-input">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={showCustom ? "custom" : platformRole || ""} onChange={choose}>
        <option value="">{t("Choose a role")}</option>
        {roles.map(([role, name]) => <option key={role} value={role}>{t(name)}</option>)}
        <option value="custom">{t("Custom role")}</option>
      </select>
    </div>
    {showCustom && <Input label={t("Custom {role}", { role: label.toLowerCase() })} value={value} maxLength={100}
      onChange={(event) => onChange(event.target.value)} />}
  </>;
}
