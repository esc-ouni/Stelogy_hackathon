import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Spinner from "./Spinner.jsx";
import ApprovalSteps from "./ApprovalSteps.jsx";
import SubmissionReviewsTable, { reviewLabels } from "./SubmissionReviewsTable.jsx";

export { reviewLabels } from "./SubmissionReviewsTable.jsx";

export default function SubmissionReviewsPage({ token, request }) {
  const { submissionId } = useParams();
  return <SubmissionReviews key={submissionId || "inbox"} submissionId={submissionId} token={token} request={request} />;
}

function ReviewAnswers({ fields, responses, signature }) {
  const labels = new Map(fields.map(({ name, label }) => [name, label]));
  const answers = new Map(Object.entries(responses));
  const names = new Set([...labels.keys(), ...answers.keys()]);

  if (!names.size && !signature) return <p className="review-answers-empty">This submission has no fields to review.</p>;

  return (
    <>
      <div className="review-answer-columns" aria-hidden="true">
        <span>Form field</span>
        <span>Submitted answer</span>
      </div>
      <dl className="review-answer-list">
        {[...names].map((name) => {
          const value = answers.get(name);
          const choices = Array.isArray(value) ? value : null;
          const text = typeof value === "boolean" ? (value ? "Yes" : "No") : String(value ?? "");
          const empty = choices ? choices.length === 0 : text.trim() === "";

          return (
            <div className="review-answer-row" key={name}>
              <dt>{labels.get(name) || name}</dt>
              <dd className={`review-answer-value${empty ? " review-answer-empty" : ""}`}>
                {empty ? "No answer" : choices ? (
                  <ul className="review-answer-options">
                    {choices.map((choice, index) => <li key={index}>{String(choice)}</li>)}
                  </ul>
                ) : text}
              </dd>
            </div>
          );
        })}
        {signature && (
          <div className="review-answer-row">
            <dt>Signature</dt>
            <dd className="review-answer-value review-signature">
              <img src={`data:image/png;base64,${signature}`} alt="Submitted signature" />
            </dd>
          </div>
        )}
      </dl>
    </>
  );
}

function SubmissionReviews({ submissionId, token, request }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [generatingPdf, setGeneratingPdf] = useState(false);
  const path = submissionId ? `/api/submission-reviews/${submissionId}` : "/api/submission-reviews";

  useEffect(() => {
    let active = true;
    request(path, { token })
      .then((result) => { if (active) setData(result); })
      .catch((requestError) => { if (active) setError(requestError.message); });
    return () => { active = false; };
  }, [path, request, token]);

  async function decide(decision) {
    setBusy(true);
    setError("");
    try {
      const result = await request(`${path}/decision`, {
        token, method: "POST", body: JSON.stringify({ decision }),
      });
      setData((current) => ({ ...current, ...result }));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function downloadPdf() {
    setGeneratingPdf(true);
    setError("");
    try {
      const pdf = await request(`${path}/pdf`, { token, responseType: "blob" });
      const url = URL.createObjectURL(pdf);
      const link = document.createElement("a");
      link.href = url;
      link.download = `submission-${submissionId}.pdf`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setGeneratingPdf(false);
    }
  }

  return (
    <div className="page-content">
      {submissionId && <Link className="back-link" to="/reviews">← All reviews</Link>}
      <div className={`form-detail-heading${submissionId ? " submission-review-heading" : ""}`}>
        <div>
          <h1>{submissionId ? data?.form_title || "Review submission" : "Submission reviews"}</h1>
          {submissionId && data && (
            <p className="muted">Version {data.form_version} · Submitted <time dateTime={data.submitted_at}>{new Date(data.submitted_at).toLocaleString()}</time></p>
          )}
        </div>
        {submissionId && data && (
          <div className="submission-review-actions">
            <span className={`status-pill ${data.status}`} role="status">{reviewLabels[data.status]}</span>
            <button type="button" className="button button-outline" disabled={generatingPdf} onClick={downloadPdf}>
              {generatingPdf ? "Generating PDF…" : "Generate PDF"}
            </button>
          </div>
        )}
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
      {!data && !error && <Spinner label="Loading reviews…" />}
      {submissionId && data && (
        <section className="submission-review-card" aria-label="Submitted answers">
          <ApprovalSteps review={data} showDates />
          <ReviewAnswers fields={data.fields} responses={data.responses} signature={data.signature_png} />
          {(data.can_decide ?? data.status === "pending") && (
            <footer className="submission-review-footer">
              <button type="button" className="button button-primary" disabled={busy} onClick={() => decide("approved")}>Approve response</button>
              <button type="button" className="button button-outline" disabled={busy} onClick={() => decide("rejected")}>Reject response</button>
            </footer>
          )}
          {data.status !== "pending" && data.decided_at && (
            <footer className="submission-review-footer">
              <p>Decision recorded <time dateTime={data.decided_at}>{new Date(data.decided_at).toLocaleString()}</time></p>
            </footer>
          )}
        </section>
      )}
      {!submissionId && data && <SubmissionReviewsTable data={data} />}
    </div>
  );
}
