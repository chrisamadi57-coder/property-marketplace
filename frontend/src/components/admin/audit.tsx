"use client";

import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Input, Pager } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";
import { formatDateTime, shortId } from "@/lib/format";
import type { AuditOut } from "@/lib/types";

const LIMIT = 50;

function compact(value: Record<string, unknown> | null): string {
  if (!value) return "—";
  const parts = Object.entries(value).map(([k, v]) => `${k}: ${String(v)}`);
  return parts.length > 0 ? parts.join(" · ") : "—";
}

export function AdminAudit() {
  const [rows, setRows] = React.useState<AuditOut[]>([]);
  const [offset, setOffset] = React.useState(0);
  const [entityType, setEntityType] = React.useState("");
  const [applied, setApplied] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async (type: string, nextOffset: number) => {
    setError(null);
    try {
      const query = type
        ? `entity_type=${encodeURIComponent(type)}&`
        : "";
      const result = await apiRequest<AuditOut[]>(
        `/admin/audit-logs?${query}limit=${LIMIT}&offset=${nextOffset}`,
      );
      setRows(result);
      setOffset(nextOffset);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void (async () => {
      await load("", 0);
    })();
  }, [load]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Audit log</CardTitle>
        <CardDescription>
          Every administrator decision, newest first as stored. Filter by entity type such as
          listing, agent, user or document.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setApplied(entityType.trim());
            void load(entityType.trim(), 0);
          }}
        >
          <label className="min-w-52 flex-1 text-sm">
            <span className="mb-1 block font-medium">Entity type (optional)</span>
            <Input
              value={entityType}
              onChange={(event) => setEntityType(event.target.value)}
              placeholder="listing"
            />
          </label>
          <Button type="submit" variant="outline" size="sm">
            Filter
          </Button>
        </form>
        <ErrorBox message={error} />
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading audit log…</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No audit entries match.</p>
        ) : (
          <ul className="divide-y text-sm">
            {rows.map((row) => (
              <li key={row.id} className="py-2">
                <span className="font-medium">{row.action}</span>{" "}
                <span className="text-muted-foreground">
                  {row.entity_type} {shortId(row.entity_id)} ·{" "}
                  {row.actor_id ? `by ${shortId(row.actor_id)}` : "system"} ·{" "}
                  {formatDateTime(row.created_at)}
                </span>
                <span className="block text-muted-foreground">
                  {compact(row.before)} → {compact(row.after)}
                  {row.reason ? ` · “${row.reason}”` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
        <Pager
          offset={offset}
          limit={LIMIT}
          count={rows.length}
          onChange={(next) => void load(applied, next)}
        />
      </CardContent>
    </Card>
  );
}
