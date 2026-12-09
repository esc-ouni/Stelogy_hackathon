import React from "react";
import { Link } from "react-router-dom";
import Spinner from "./Spinner.jsx";

export default function GenerationProgress({ job, busy, reconnecting, diagnostics, error, onDismiss }) {
  if (!busy && !job && !error) return null;

  const steps = job?.progress_steps ?? [];
  const completed = job?.status === "completed";
  const draftCount = job?.form_ids?.length || 1;
  let currentStep = steps.at(-1);
  if (!currentStep) {
    if (!job) currentStep = "Uploading the DOCX…";
    else if (job.status === "queued") currentStep = "Waiting in the generation queue…";
    else if (job.status === "processing") currentStep = "Generating your draft…";
    else currentStep = "Checking generation status…";
  }

  return (
    <section className="generation-progress" aria-label="Form generation">
      <div className="generation-progress-heading">
        {busy ? (
          <div className="generation-progress-copy">
            <h2>Draft generation</h2>
            <Spinner label={currentStep} />
            {reconnecting && <small role="status">Reconnecting to live updates…</small>}
          </div>
        ) : (
          <h2 role={completed ? "status" : undefined}>{completed ? `${draftCount} ${draftCount === 1 ? "draft" : "drafts"} saved` : "Generation failed"}</h2>
        )}
        {!busy && (
          <button type="button" className="generation-progress-dismiss" aria-label="Dismiss generation update" onClick={onDismiss}>×</button>
        )}
      </div>
      {error && <p className="generation-progress-error" role="alert">{error}</p>}
      {steps.length > 0 && (
        <details className="generation-steps">
          <summary>Recent steps</summary>
          <ol className="stream-activity">
            {steps.map((step, index) => <li key={`${index}-${step}`}>{step}</li>)}
          </ol>
        </details>
      )}
      {diagnostics.length > 0 && (
        <details className="stream-diagnostics" open={job?.status === "failed"}>
          <summary>Provider stream diagnostics ({diagnostics.length})</summary>
          <pre>{diagnostics.map((entry) => JSON.stringify(entry, null, 2)).join("\n")}</pre>
        </details>
      )}
      {completed && job.form_id && (
        <Link className="button button-primary" to={`/forms/${job.form_id}`} onClick={onDismiss}>
          {draftCount === 1 ? "Review draft" : "Review first draft"} <span aria-hidden="true">→</span>
        </Link>
      )}
    </section>
  );
}
