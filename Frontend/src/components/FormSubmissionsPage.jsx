import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Spinner from "./Spinner.jsx";
import { reviewLabels } from "./SubmissionReviewsPage.jsx";
import ApprovalSteps from "./ApprovalSteps.jsx";

function submissionsUrl(formId, filters) {
  if (!filters.length) return `/api/forms/${formId}/submissions`;
  return `/api/forms/${formId}/submissions?filters=${encodeURIComponent(JSON.stringify(filters))}`;
}

function buildSubmissionFilters(form, values) {
  if (!form.storage_schema) return [];
  return form.storage_schema.fields.flatMap((storageField) => {
    const formField = form.fields.find((field) => field.name === storageField.name);
    const value = values[storageField.name] || {};
    if (formField?.type === "select" || formField?.type === "radio") {
      return value.value ? [{
        field: storageField.name,
        operator: "eq",
        value: value.value,
      }] : [];
    }
    if (storageField.storage_type === "text_array") {
      return value.value ? [{
        field: storageField.name,
        operator: "contains",
        value: [value.value],
      }] : [];
    }
    if (storageField.storage_type === "number") {
      const filters = [];
      if (value.min !== undefined && value.min !== "") {
        const minimum = Number(value.min);
        if (Number.isFinite(minimum)) {
          filters.push({ field: storageField.name, operator: "gte", value: minimum });
        }
      }
      if (value.max !== undefined && value.max !== "") {
        const maximum = Number(value.max);
        if (Number.isFinite(maximum)) {
          filters.push({ field: storageField.name, operator: "lte", value: maximum });
        }
      }
      return filters;
    }
    if (storageField.storage_type === "date") {
      const filters = [];
      if (value.from) filters.push({ field: storageField.name, operator: "gte", value: value.from });
      if (value.to) filters.push({ field: storageField.name, operator: "lte", value: value.to });
      return filters;
    }
    if (storageField.storage_type === "boolean") {
      return value.value === "true" || value.value === "false"
        ? [{ field: storageField.name, operator: "eq", value: value.value === "true" }]
        : [];
    }
    return value.value?.trim()
      ? [{
        field: storageField.name,
        operator: "contains",
        value: value.value.trim(),
      }]
      : [];
  });
}

export default function FormSubmissionsPage({ token, request }) {
  const { formId } = useParams();
  return <FormSubmissions key={formId} formId={formId} token={token} request={request} />;
}

function FormSubmissions({ formId, token, request }) {
  const [form, setForm] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [filterValues, setFilterValues] = useState({});
  const [appliedFilters, setAppliedFilters] = useState([]);
  const [error, setError] = useState("");
  const [filtersBusy, setFiltersBusy] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([
      request(`/api/forms/${formId}`, { token }),
      request(submissionsUrl(formId, []), { token }),
    ]).then(([formResult, submissionResult]) => {
      if (active) {
        setForm(formResult);
        setSubmissions(submissionResult);
      }
    }).catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [formId, request, token]);

  function updateFilterValue(name, key, value) {
    setFilterValues((current) => ({
      ...current,
      [name]: { ...current[name], [key]: value },
    }));
  }

  async function loadFilteredResponses(filters) {
    setFiltersBusy(true);
    setError("");
    try {
      const result = await request(submissionsUrl(formId, filters), { token });
      setSubmissions(result);
      setAppliedFilters(filters);
      return true;
    } catch (requestError) {
      setError(requestError.message);
      return false;
    } finally {
      setFiltersBusy(false);
    }
  }

  function applySubmissionFilters(event) {
    event.preventDefault();
    return loadFilteredResponses(buildSubmissionFilters(form, filterValues));
  }

  async function clearSubmissionFilters() {
    if (await loadFilteredResponses([])) setFilterValues({});
  }

  const backLink = <Link to={`/forms/${formId}`} className="back-link">← Back to form</Link>;
  if (!form) {
    return (
      <div className="page-content">
        {backLink}
        {error ? <div className="message message-error" role="alert">{error}</div> : <Spinner label="Loading submitted responses…" />}
      </div>
    );
  }

  return (
    <div className="page-content">
      {backLink}
      <div className="form-detail-heading">
        <div>
          <h1>Submitted responses</h1>
          <p className="muted">{form.title} · Version {form.version}</p>
        </div>
        <span className="field-count" aria-live="polite">{submissions.length} {appliedFilters.length ? "matches" : "total"}</span>
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {form.storage_schema && (
        <form className="submission-filters" onSubmit={applySubmissionFilters}>
          {form.storage_schema.fields.map((storageField) => {
            const field = form.fields.find((item) => item.name === storageField.name);
            const values = filterValues[storageField.name] || {};
            return (
              <div className="submission-filter" key={storageField.name}>
                <label htmlFor={`filter-${storageField.name}`}>{field?.label || storageField.name}</label>
                {field?.type === "select" || field?.type === "radio" || storageField.storage_type === "text_array" ? (
                  <select
                    id={`filter-${storageField.name}`}
                    value={values.value || ""}
                    onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                  >
                    <option value="">All</option>
                    {(field?.options || []).map((option) => <option key={option} value={option}>{option}</option>)}
                  </select>
                ) : storageField.storage_type === "number" ? (
                  <div className="filter-range">
                    <input
                      aria-label={`${field?.label || storageField.name} minimum`}
                      type="number"
                      step="any"
                      value={values.min || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "min", event.target.value)}
                      placeholder="Min"
                    />
                    <input
                      aria-label={`${field?.label || storageField.name} maximum`}
                      type="number"
                      step="any"
                      value={values.max || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "max", event.target.value)}
                      placeholder="Max"
                    />
                  </div>
                ) : storageField.storage_type === "date" ? (
                  <div className="filter-range">
                    <input
                      aria-label={`${field?.label || storageField.name} start date`}
                      type="date"
                      value={values.from || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "from", event.target.value)}
                    />
                    <input
                      aria-label={`${field?.label || storageField.name} end date`}
                      type="date"
                      value={values.to || ""}
                      onChange={(event) => updateFilterValue(storageField.name, "to", event.target.value)}
                    />
                  </div>
                ) : storageField.storage_type === "boolean" ? (
                  <select
                    id={`filter-${storageField.name}`}
                    value={values.value || ""}
                    onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                  >
                    <option value="">All</option>
                    <option value="true">Yes</option>
                    <option value="false">No</option>
                  </select>
                ) : (
                  <input
                    id={`filter-${storageField.name}`}
                    type="search"
                    value={values.value || ""}
                    onChange={(event) => updateFilterValue(storageField.name, "value", event.target.value)}
                    placeholder="Contains…"
                  />
                )}
              </div>
            );
          })}
          <div className="submission-filter-actions">
            <button className="button button-primary" type="submit" disabled={filtersBusy}>{filtersBusy ? "Filtering…" : "Apply filters"}</button>
            <button className="button button-outline" type="button" onClick={clearSubmissionFilters} disabled={filtersBusy}>Clear</button>
          </div>
        </form>
      )}
      {submissions.length ? (
        <div className="submission-list">
          {submissions.map((submission) => (
            <article className="submission-card" key={submission.id}>
              <div className="submission-heading"><strong>{submission.respondent_type === "hr" ? "HR response" : `${submission.respondent_first_name || ""} ${submission.respondent_last_name || ""} · ${submission.respondent_email || "Recipient"}`}</strong><small>{new Date(submission.submitted_at).toLocaleString()}</small></div>
              {submission.review && <div className="submission-answer"><span>Review</span><strong>{reviewLabels[submission.review.status]}</strong>
                <ApprovalSteps review={submission.review} />
                {submission.review.decided_at && <span>{new Date(submission.review.decided_at).toLocaleString()}</span>}
                {submission.review.notification_status === "failed" && <span>The reviewer email could not be sent.</span>}
              </div>}
              {Object.entries(submission.responses).map(([name, value]) => {
                const field = form.fields.find((item) => item.name === name);
                return <div className="submission-answer" key={name}><span>{field?.label || name}</span><strong>{Array.isArray(value) ? value.join(", ") : String(value)}</strong></div>;
              })}
            </article>
          ))}
        </div>
      ) : <div className="empty-state compact-empty"><strong>{appliedFilters.length ? "No matching responses" : "No responses yet"}</strong><p>{appliedFilters.length ? "Change or clear the filters to see more responses." : "HR and invited recipient submissions will appear here."}</p></div>}
    </div>
  );
}
