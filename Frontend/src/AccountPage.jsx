import React from "react";
import { UserButton } from "@clerk/react";
import { useLanguage } from "./i18n.jsx";
import { workspaceDomain } from "./Brand.jsx";
import { roleLabels } from "./roles.js";

const roleDescriptions = {
  requester: "Start a request from a published template and track your own dossiers.",
  template_admin: "Import Word documents and review, publish, and share the templates you manage.",
  validator: "Approve or refuse the dossiers assigned to you for review.",
  hr_manager: "Manage the templates and dossiers in your scope, including reminders and cancellation.",
};

export default function AccountPage({ profile, name }) {
  const { t, date } = useLanguage();
  return <div className="page-content workflow-page account-page">
    <h1>{t("Your account")}</h1>
    <section className="upload-card workflow-stack" aria-label={t("Account information")}>
      <div className="account-heading">
        <UserButton />
        <div>
          <strong>{name || profile.email}</strong>
          <p className="muted">{t("Use the avatar menu to manage your sign-in details or sign out.")}</p>
        </div>
      </div>
      <dl className="account-details">
        <div><dt>{t("Email address")}</dt><dd>{profile.email}</dd></div>
        <div><dt>{t("Workspace domain")}</dt><dd>{workspaceDomain}</dd></div>
        <div><dt>{t("Workspace access since")}</dt><dd>{date(profile.created_at, { dateStyle: "long" })}</dd></div>
      </dl>
    </section>
    <section className="upload-card workflow-stack">
      <h2>{t("Your roles")}</h2>
      <dl className="account-roles">
        {profile.roles.map((role) => <div key={role}>
          <dt><span className="role-badge">{t(roleLabels[role] || role)}</span></dt>
          {roleDescriptions[role] && <dd>{t(roleDescriptions[role])}</dd>}
        </div>)}
      </dl>
    </section>
  </div>;
}
