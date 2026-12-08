import { useEffect, useMemo, useState } from "react";
import { apiRequest } from "./api.js";

const empty = { record: null, error: "", errorStatus: null };

export function useRecord(path, token) {
  const [attempt, setAttempt] = useState(0);
  const request = useMemo(() => ({ path, token, attempt }), [path, token, attempt]);
  const [state, setState] = useState(null);
  const result = state?.request === request ? state : empty;

  function update(key, value) {
    setState((previous) => {
      const current = previous?.request === request ? previous : empty;
      return { ...current, request, [key]: typeof value === "function" ? value(current[key]) : value };
    });
  }

  useEffect(() => {
    if (!request.path) return;
    const controller = new AbortController();
    const { signal } = controller;
    apiRequest(request.path, { token: request.token, signal }).then(
      (record) => { if (!signal.aborted) setState({ ...empty, request, record }); },
      (error) => { if (!signal.aborted) setState({ ...empty, request, error: error.message, errorStatus: error.status }); },
    );
    return () => controller.abort();
  }, [request]);

  return {
    record: result.record,
    error: result.error,
    errorStatus: result.errorStatus,
    setRecord: (value) => update("record", value),
    setError: (value) => update("error", value),
    reload: () => setAttempt((current) => current + 1),
  };
}
