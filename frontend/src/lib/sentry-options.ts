// Shared Sentry options for browser, server and edge. Off unless a DSN is set:
// with no DSN the SDK initialises to a no-op and nothing is sent anywhere.
import type { ErrorEvent } from "@sentry/nextjs";

const SENSITIVE = /password|passwd|pwd|token|secret|authorization|cookie|api[-_]?key|email|phone/i;

function scrubValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(scrubValue);
  if (typeof value === "object" && value !== null) {
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [
        key,
        SENSITIVE.test(key) ? "[Filtered]" : scrubValue(item),
      ]),
    );
  }
  return value;
}

function beforeSend(event: ErrorEvent): ErrorEvent {
  if (event.request) {
    if (event.request.headers) {
      event.request.headers = scrubValue(event.request.headers) as Record<string, string>;
    }
    delete event.request.cookies;
    if (event.request.data !== undefined) {
      event.request.data = scrubValue(event.request.data);
    }
  }
  if (event.user) {
    event.user = event.user.id ? { id: event.user.id } : undefined;
  }
  if (event.extra) event.extra = scrubValue(event.extra) as Record<string, unknown>;
  return event;
}

function sampleRate(value: string | undefined): number {
  const parsed = Number(value ?? "0");
  return Number.isFinite(parsed) && parsed >= 0 && parsed <= 1 ? parsed : 0;
}

const environment =
  process.env.SENTRY_ENVIRONMENT ??
  (process.env.NODE_ENV === "production" ? "production" : "development");

export function serverOptions() {
  return {
    dsn: process.env.SENTRY_DSN ?? process.env.NEXT_PUBLIC_SENTRY_DSN,
    environment,
    release: process.env.SENTRY_RELEASE,
    tracesSampleRate: sampleRate(process.env.SENTRY_TRACES_SAMPLE_RATE),
    dataCollection: { userInfo: false, cookies: false, httpBodies: [] },
    beforeSend,
  };
}

export function clientOptions() {
  return {
    dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
    environment,
    release: process.env.NEXT_PUBLIC_SENTRY_RELEASE ?? process.env.SENTRY_RELEASE,
    tracesSampleRate: sampleRate(process.env.NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE),
    dataCollection: { userInfo: false, cookies: false, httpBodies: [] },
    beforeSend,
  };
}
