"use client";

import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Field, Input } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { AgentOut, SessionOut } from "@/lib/types";

export function ProfileCard({
  agent,
  onChanged,
}: {
  agent: AgentOut;
  onChanged: () => Promise<void> | void;
}) {
  const [businessName, setBusinessName] = React.useState(agent.business_name ?? "");
  const [error, setError] = React.useState<string | null>(null);
  const [saved, setSaved] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [sessions, setSessions] = React.useState<SessionOut[]>([]);

  const loadSessions = React.useCallback(async () => {
    try {
      setSessions(await apiRequest<SessionOut[]>("/auth/sessions"));
    } catch {
      setSessions([]);
    }
  }, []);

  React.useEffect(() => {
    void (async () => {
      await loadSessions();
    })();
  }, [loadSessions]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await apiRequest(`/agents/${agent.id}`, {
        method: "PATCH",
        json: { business_name: businessName.trim() ? businessName.trim() : null },
      });
      setSaved(true);
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  async function revoke(sessionId: string) {
    setError(null);
    try {
      await apiRequest(`/auth/sessions/${sessionId}`, { method: "DELETE" });
      await loadSessions();
    } catch (caught) {
      setError(errorText(caught));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Profile</CardTitle>
        <CardDescription>
          Your business name appears on your public listings once your business is verified.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => void save(event)}>
          <div className="min-w-56 flex-1">
            <Field label="Business name (optional)" htmlFor="business_name">
              <Input
                id="business_name"
                value={businessName}
                onChange={(event) => setBusinessName(event.target.value)}
              />
            </Field>
          </div>
          <Button type="submit" variant="outline" size="sm" disabled={busy}>
            Save
          </Button>
          {saved ? <span className="text-sm text-muted-foreground">Saved.</span> : null}
        </form>

        <div>
          <h3 className="mb-2 text-sm font-medium">Your live sessions</h3>
          {sessions.length === 0 ? (
            <p className="text-sm text-muted-foreground">Could not load sessions.</p>
          ) : (
            <ul className="divide-y text-sm">
              {sessions.map((session) => (
                <li key={session.id} className="flex flex-wrap items-center gap-2 py-2">
                  <span>
                    {session.current ? "This device" : "Another session"} · last used{" "}
                    {formatDateTime(session.last_seen_at)} · expires{" "}
                    {formatDateTime(session.expires_at)}
                  </span>
                  {!session.current ? (
                    <Button variant="ghost" size="sm" onClick={() => void revoke(session.id)}>
                      Revoke
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
        <ErrorBox message={error} />
      </CardContent>
    </Card>
  );
}
