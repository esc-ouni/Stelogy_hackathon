import React from "react";
import { useLanguage } from "./i18n.jsx";
import { Action, Feedback } from "./workflow.jsx";

export default function ListPagination({ page }) {
  const { t } = useLanguage();
  return <>
    <Feedback error={page.error} />
    {(page.next || page.error) && <div className="list-pagination">
      <Action disabled={page.loading} onClick={page.loadMore}>
        {t(page.loading ? "Loading more…" : page.error ? "Try again" : "Load more")}
      </Action>
    </div>}
  </>;
}
