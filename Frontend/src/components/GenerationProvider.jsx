import React, { createContext, useEffect, useRef, useState } from "react";
import GenerationProgress from "./GenerationProgress.jsx";

export const ACTIVE_GENERATION_JOB = "active-generation-job-id";
export const GenerationContext = createContext(null);
const finishedStatuses = ["completed", "failed"];

export default function GenerationProvider({ children, token, request, apiUrl }) {
  const [job, setJob] = useState(() => {
    const id = sessionStorage.getItem(ACTIVE_GENERATION_JOB);
    return id ? { id } : null;
  });
  const [uploading, setUploading] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [diagnostics, setDiagnostics] = useState([]);
  const [requestError, setRequestError] = useState("");
  const uploadRequest = useRef(null);
  const busy = uploading || Boolean(job && !finishedStatuses.includes(job.status));
  const jobId = busy ? job?.id : null;
  const error = requestError || (job?.status === "failed" ? job.error || "The form could not be generated." : "");

  useEffect(() => () => uploadRequest.current?.abort(), []);

  function dismiss() {
    setJob(null);
    setDiagnostics([]);
    setRequestError("");
  }

  async function startGeneration(file, model) {
    if (busy || uploadRequest.current) return;
    const upload = new AbortController();
    uploadRequest.current = upload;
    dismiss();
    setUploading(true);
    const body = new FormData();
    body.append("file", file);
    body.append("model", model);
    try {
      const newJob = await request("/api/forms/generate", {
        token,
        method: "POST",
        body,
        signal: upload.signal,
      });
      if (upload.signal.aborted) return;
      if (!finishedStatuses.includes(newJob.status)) {
        sessionStorage.setItem(ACTIVE_GENERATION_JOB, newJob.id);
      }
      setJob(newJob);
    } catch (error) {
      if (!upload.signal.aborted) setRequestError(error.message);
    } finally {
      uploadRequest.current = null;
      if (!upload.signal.aborted) setUploading(false);
    }
  }

  useEffect(() => {
    if (!jobId) return undefined;
    let active = true;
    let terminal = false;
    let updateCount = 0;
    let socket;
    let retryTimer;

    function stopTracking() {
      terminal = true;
      clearTimeout(retryTimer);
      sessionStorage.removeItem(ACTIVE_GENERATION_JOB);
      setReconnecting(false);
      socket?.close();
    }

    function applyJobUpdate(updatedJob) {
      if (!active || terminal || updatedJob?.id !== jobId) return;
      updateCount += 1;
      setJob(updatedJob);
      if (finishedStatuses.includes(updatedJob.status)) stopTracking();
    }

    async function refreshJob() {
      const updatesAtRequest = updateCount;
      try {
        const currentJob = await request(`/api/form-generation-jobs/${jobId}`, { token });
        if (updatesAtRequest === updateCount) applyJobUpdate(currentJob);
      } catch (error) {
        if (active && !terminal && error.status === 404) {
          setJob(null);
          setRequestError(error.message);
          stopTracking();
        }
      }
    }

    function retryConnection() {
      if (!active || terminal) return;
      setReconnecting(true);
      void refreshJob();
      retryTimer = setTimeout(connect, 2000);
    }

    async function connect() {
      if (!active || terminal) return;
      try {
        const socketToken = await token();
        if (!active || terminal) return;
        const socketUrl = `${apiUrl.replace(/^http/, "ws")}/api/ws/form-generation?token=${encodeURIComponent(socketToken)}`;
        socket = new WebSocket(socketUrl);
      } catch {
        retryConnection();
        return;
      }
      socket.onopen = () => {
        if (!active || terminal) return;
        setReconnecting(false);
        void refreshJob();
      };
      socket.onmessage = (event) => {
        if (!active || terminal) return;
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          return;
        }
        if (!message || (message.job_id && message.job_id !== jobId)) return;
        if (message.type === "job_update" || message.type === "progress") {
          applyJobUpdate(message.job);
        } else if (message.type === "diagnostic") {
          setDiagnostics((current) => [...current, message.data]);
        }
      };
      socket.onerror = () => socket.close();
      socket.onclose = retryConnection;
    }

    void refreshJob();
    void connect();
    return () => {
      active = false;
      clearTimeout(retryTimer);
      socket?.close();
    };
  }, [jobId, token, request, apiUrl]);

  return (
    <GenerationContext.Provider value={{ busy, startGeneration }}>
      {children}
      <GenerationProgress job={job} busy={busy} reconnecting={reconnecting} diagnostics={diagnostics} error={error} onDismiss={dismiss} />
    </GenerationContext.Provider>
  );
}
