import { parseApiError } from "./errors";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "/api/v1";

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const headers = new Headers(init.headers);
    if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    const res = await fetch(`${API_BASE}${path}`, {
      credentials: "same-origin",
      ...init,
      headers,
      signal: init.signal ?? controller.signal,
    });
    if (!res.ok) throw await parseApiError(res);
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    return (text ? JSON.parse(text) : undefined) as T;
  } finally {
    clearTimeout(timeout);
  }
}
