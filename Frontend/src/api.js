export const API_URL = import.meta.env.VITE_API_URL || window.location.origin;

export async function apiRequest(path, { token, ...options } = {}) {
  const headers = new Headers(options.headers || {});
  const accessToken = typeof token === "function" ? await token() : token;
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_URL}${path}`, { ...options, headers });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((item) => item.msg).join("; ")
      : result.detail;
    throw new Error(detail || "The request could not be completed.");
  }
  return result;
}
