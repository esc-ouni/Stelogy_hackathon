import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest } from "./api.js";

const PAGE_SIZE = 12;
const initialPage = { records: null, next: null, loading: true, error: "" };

export function usePagedRecords(path, token, language, revision) {
  const [page, setPage] = useState(initialPage);
  const request = useRef(null);

  const fetchPage = useCallback(async (before) => {
    if (request.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    request.current = controller;
    setPage((current) => ({ ...current, loading: true, error: "" }));
    const query = new URLSearchParams({ limit: PAGE_SIZE + 1 });
    if (before) query.set("before", before);

    try {
      const separator = path.includes("?") ? "&" : "?";
      const result = await apiRequest(`${path}${separator}${query}`, { token, signal });
      if (signal.aborted) return;
      const records = result.slice(0, PAGE_SIZE);
      const next = result.length > PAGE_SIZE ? records.at(-1).id : null;
      setPage((current) => {
        const existing = current.records || [];
        const loaded = new Set(existing.map((record) => record.id));
        return { records: [...existing, ...records.filter((record) => !loaded.has(record.id))], next, loading: false, error: "" };
      });
    } catch (failure) {
      if (!signal.aborted) setPage((current) => ({ ...current, loading: false, error: failure.message }));
    } finally {
      if (request.current === controller) request.current = null;
    }
  }, [path, token]);

  useEffect(() => {
    setPage(initialPage);
    fetchPage();
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [fetchPage, language, revision]);

  const updateRecords = useCallback((update) => {
    setPage((current) => ({ ...current, records: update(current.records || []) }));
  }, []);

  return { ...page, loadMore: () => fetchPage(page.next), updateRecords };
}
