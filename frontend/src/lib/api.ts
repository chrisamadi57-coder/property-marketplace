"use client";

// Client for the API, always through the same-origin proxy in
// app/api/v1/[...path]. The CSRF token lives only in memory; a page load
// gets a fresh one from GET /auth/me. It is never written to storage.

let csrfToken: string | null = null;

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function detailMessage(data: unknown, status: number): string {
  if (typeof data !== "object" || data === null || !("detail" in data)) {
    return `Request failed (${status})`;
  }
  const detail = (data as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item !== "object" || item === null) return null;
        const loc = (item as { loc?: unknown }).loc;
        const msg = (item as { msg?: unknown }).msg;
        if (typeof msg !== "string") return null;
        const field = Array.isArray(loc)
          ? loc
              .filter((part) => part !== "body")
              .map(String)
              .join(" ")
          : "";
        return field ? `${field}: ${msg}` : msg;
      })
      .filter((part): part is string => part !== null);
    if (parts.length > 0) return parts.join("; ");
  }
  return `Request failed (${status})`;
}

export function clearCsrf(): void {
  csrfToken = null;
}

export async function apiRequest<T>(
  path: string,
  init: { method?: string; json?: unknown; form?: FormData } = {},
): Promise<T> {
  const method = init.method ?? "GET";
  const headers: Record<string, string> = {};
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const response = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: init.form ?? (init.json !== undefined ? JSON.stringify(init.json) : undefined),
  });

  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(detailMessage(data, response.status), response.status);

  if (typeof data === "object" && data !== null && "csrf_token" in data) {
    const token = (data as { csrf_token?: unknown }).csrf_token;
    if (typeof token === "string") csrfToken = token;
  }
  return data as T;
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong. Please try again.";
}
