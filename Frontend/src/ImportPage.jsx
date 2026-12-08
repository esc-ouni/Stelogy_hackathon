import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "./api.js";

export function ImportPage({ token }) {
  const [file, setFile] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let current = true;
    let timer;
    async function refresh() {
      try {
        const result = await apiRequest("/api/form-generation-jobs", { token });
        if (current) setJobs(result);
      } catch (failure) {
        if (current) setError(failure.message);
      } finally {
        if (current) timer = setTimeout(refresh, 3000);
      }
    }
    refresh();
    return () => { current = false; clearTimeout(timer); };
  }, [token]);

  async function upload(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", file);
      const job = await apiRequest("/api/forms/generate", { token, method: "POST", body });
      setJobs((items) => [job, ...items.filter((item) => item.id !== job.id)]);
      setFile(null);
      event.target.reset();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="page-content workflow-page">
    <h1>Import a Word template</h1>
    <form onSubmit={upload} className="upload-card workflow-stack">
      <label className="workflow-input">Blank Word document (.docx, up to 20 MB)
        <input type="file" accept=".docx" required onChange={(event) => setFile(event.target.files[0])} />
      </label>
      <p className="muted">The AI provider receives the extracted document text. Review each proposed form before publishing.</p>
      <button className="button button-primary" disabled={busy || !file}>Generate drafts</button>
    </form>
    {error && <p role="alert" className="message message-error">{error}</p>}
    {jobs.map((job) => <section key={job.id} className="upload-card workflow-stack">
      <h2>{job.source_filename}</h2><span>{job.status}</span>
      {job.error && <p role="alert">{job.error}</p>}
      {job.form_ids.map((id, index) => <Link className="text-button" key={id} to={`/templates/${id}`}>Review draft {index + 1}</Link>)}
    </section>)}
  </div>;
}
