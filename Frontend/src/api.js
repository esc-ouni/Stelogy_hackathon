import { translate } from "./i18n.jsx";

const API_URL = import.meta.env.VITE_API_URL || window.location.origin;

async function authenticatedFetch(path, { token, ...options } = {}) {
  options.signal?.throwIfAborted();
  const headers = new Headers(options.headers || {});
  headers.set("Accept-Language", document.documentElement.lang || "en");
  const accessToken = typeof token === "function" ? await token() : token;
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  return fetch(`${API_URL}${path}`, { ...options, headers });
}

export async function apiRequest(path, options) {
  const response = await authenticatedFetch(path, options);
  if (response.status === 204) return;
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw responseError(response, result, "The request could not be completed.");
  return result;
}

function responseError(response, result, fallback) {
  const detail = Array.isArray(result.detail)
    ? result.detail.map((item) => item.msg).join("; ")
    : result.detail;
  const failure = new Error(detail || translate(document.documentElement.lang, fallback));
  failure.status = response.status;
  return failure;
}

export async function downloadFile(path, token, filename) {
  const response = await authenticatedFetch(path, { token });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw responseError(response, result, "The document could not be downloaded.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
