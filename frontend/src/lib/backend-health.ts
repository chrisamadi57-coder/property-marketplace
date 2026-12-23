// Server-only: the browser never talks to the API directly.
export type Status = "ok" | "unavailable";

export type BackendHealth = { api: Status; database: Status; redis: Status };

const DOWN: BackendHealth = { api: "unavailable", database: "unavailable", redis: "unavailable" };

const toStatus = (value: unknown): Status => (value === "ok" ? "ok" : "unavailable");

export async function getBackendHealth(): Promise<BackendHealth> {
  const base = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";
  try {
    const response = await fetch(`${base}/health/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    // 503 still carries a body that says which dependency is down.
    if (response.status !== 200 && response.status !== 503) return DOWN;
    const body: unknown = await response.json();
    const checks = (body as { checks?: Record<string, unknown> }).checks;
    if (!checks) return DOWN;
    return { api: "ok", database: toStatus(checks.database), redis: toStatus(checks.redis) };
  } catch {
    return DOWN;
  }
}
