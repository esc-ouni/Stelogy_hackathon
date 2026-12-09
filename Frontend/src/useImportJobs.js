import { useEffect, useState } from "react";
import { apiRequest } from "./api.js";
import { usePagedRecords } from "./usePagedRecords.js";

const jobsPath = "/api/form-generation-jobs";
const pollInterval = 3000;
const statusBatchSize = 50;
const isActive = (job) => job.status === "queued" || job.status === "processing";

export function useImportJobs(token, language) {
  const page = usePagedRecords(jobsPath, token, language);
  const { updateRecords } = page;
  const active = page.records?.filter(isActive).map((job) => job.id).join(",") || "";
  const [refreshError, setRefreshError] = useState("");

  useEffect(() => {
    setRefreshError("");
    if (!active) return;

    const controller = new AbortController();
    const { signal } = controller;
    const ids = active.split(",");
    let timer;
    let inFlight = false;

    function schedule(delay) {
      clearTimeout(timer);
      if (!signal.aborted && !document.hidden) timer = setTimeout(refresh, delay);
    }

    async function refresh() {
      if (signal.aborted || document.hidden || inFlight) return;
      inFlight = true;
      try {
        const requests = [];
        for (let index = 0; index < ids.length; index += statusBatchSize) {
          const query = new URLSearchParams(ids.slice(index, index + statusBatchSize).map((id) => ["job_id", id]));
          requests.push(apiRequest(`${jobsPath}?${query}`, { token, signal }));
        }
        const changes = (await Promise.all(requests)).flat();
        if (signal.aborted) return;
        const byId = new Map(changes.map((job) => [job.id, job]));
        updateRecords((jobs) => jobs.map((job) => byId.get(job.id) || job));
        setRefreshError("");
        if (changes.some(isActive)) schedule(pollInterval);
      } catch (failure) {
        if (signal.aborted) return;
        setRefreshError(failure.message);
        schedule(pollInterval * 2);
      } finally {
        inFlight = false;
      }
    }

    function onVisibilityChange() {
      clearTimeout(timer);
      if (!document.hidden) refresh();
    }

    schedule(pollInterval);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [active, token, language, updateRecords]);

  function addJob(job) {
    updateRecords((jobs) => jobs.some((existing) => existing.id === job.id) ? jobs : [job, ...jobs]);
  }

  return { page, addJob, hasActiveJobs: Boolean(active), refreshError };
}
