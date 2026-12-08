import React from "react";
import { Link } from "react-router-dom";
import { useLanguage } from "./i18n.jsx";
import ListPagination from "./ListPagination.jsx";
import { usePagedRecords } from "./usePagedRecords.js";
import { statusLabels } from "./workflow.jsx";

export default function DossiersPage({ token }) {
  const { t } = useLanguage();
  const page = usePagedRecords("/api/dossiers", token);
  return <div className="page-content workflow-page">
    <h1>{t("Dossiers")}</h1>
    {!page.records && page.loading && <p className="muted" role="status">{t("Loading dossiers…")}</p>}
    {page.records?.length === 0 && <p className="muted">{t("No dossiers are available.")}</p>}
    <div className="form-list">{page.records?.map((dossier) => <Link className="form-list-item" key={dossier.id} to={`/dossiers/${dossier.id}`}>
      <div className="form-list-copy"><strong>{dossier.title}</strong><small>{t(statusLabels[dossier.state])}{dossier.assigned_review ? ` · ${t("Assigned to you")}` : ""}</small></div>
    </Link>)}</div>
    <ListPagination page={page} />
  </div>;
}
