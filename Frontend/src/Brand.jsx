import React from "react";
import { Link } from "react-router-dom";
import { useLanguage } from "./i18n.jsx";

export const workspaceDomain = window.location.host;

export default function Brand({ home = false }) {
  const { t } = useLanguage();
  const mark = <>
    <span className="brand-mark" aria-hidden="true">RH</span>
    <span className="brand-copy"><strong>RH Flow</strong><small>{workspaceDomain}</small></span>
  </>;

  return home
    ? <Link className="brand" to="/" aria-label={t("RH Flow home")}>{mark}</Link>
    : <div className="brand">{mark}</div>;
}
