import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useLatestGenerationNotification } from "./NotificationCenter.jsx";
import Spinner from "./Spinner.jsx";

export default function ApprovalsPage({ token, request }) {
  const latestNotification = useLatestGenerationNotification();
  const [forms, setForms] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setError("");
    request("/api/forms", { token })
      .then((result) => {
        if (active) {
          setForms(result.filter((form) => form.status === "pending_review"));
        }
      })
      .catch((requestError) => {
        if (active) setError(requestError.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [latestNotification, request, token]);

  return (
    <div className="page-content approvals-page">
      <div className="generate-heading">
        <h1>Forms awaiting approval</h1>
        <p className="muted">Review each generated form before approving it for use.</p>
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {loading ? <Spinner label="Loading forms…" /> : forms.length ? (
        <div className="form-list approvals-list">
          {forms.map((form) => (
            <Link className="form-list-item" to={`/approvals/${form.id}`} key={form.id}>
              <span className="form-list-icon">▤</span>
              <span className="form-list-copy">
                <strong>{form.title}</strong>
                <small>{form.fields.length} fields · Created {new Date(form.created_at).toLocaleDateString()}</small>
              </span>
              <span className="form-list-arrow">Review →</span>
            </Link>
          ))}
        </div>
      ) : !error ? (
        <div className="empty-state approvals-empty">
          <div className="empty-icon">✓</div>
          <strong>Nothing to approve</strong>
          <p>Generated forms awaiting review will appear here.</p>
          <Link className="button button-outline" to="/generate">Generate a form <span>→</span></Link>
        </div>
      ) : null}
    </div>
  );
}
