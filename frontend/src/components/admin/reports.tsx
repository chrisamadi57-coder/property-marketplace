"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Input, Pager, Select } from "@/components/ui/controls";
import { statusVariant } from "@/components/dashboard-shell";
import { apiRequest, errorText } from "@/lib/api";
import { formatDate, label, shortId } from "@/lib/format";
import type { ReportOut } from "@/lib/types";

const LIMIT = 20;

function ReportRow({ report, onChanged }: { report: ReportOut; onChanged: () => Promise<void> }) {
  const [reason, setReason] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const open = report.status === "open";

  async function act(action: "resolve" | "dismiss") {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/admin/reports/${report.id}/${action}`, {
        method: "POST",
        json: { reason: reason.trim() },
      });
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{label(report.reason)}</span>
        <Badge variant={statusVariant(report.status)}>{label(report.status)}</Badge>
        <span className="text-sm text-muted-foreground">
          listing {shortId(report.listing_id)} · reported by {shortId(report.reporter_id)} ·{" "}
          {formatDate(report.created_at)}
        </span>
      </div>
      {report.details ? <p className="mt-1 text-sm">“{report.details}”</p> : null}
      {report.resolution_note ? (
        <p className="mt-1 text-sm text-muted-foreground">
          Resolution: {report.resolution_note}
          {report.resolved_at ? ` · ${formatDate(report.resolved_at)}` : ""}
        </p>
      ) : null}
      {open ? (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="min-w-52 flex-1 text-sm">
            <span className="mb-1 block font-medium">Resolution note (required)</span>
            <Input
              aria-label="Resolution note"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          <Button size="sm" disabled={busy || reason.trim().length < 3} onClick={() => void act("resolve")}>
            Resolve
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={busy || reason.trim().length < 3}
            onClick={() => void act("dismiss")}
          >
            Dismiss
          </Button>
        </div>
      ) : null}
      <ErrorBox message={error} />
    </li>
  );
}

export function AdminReports() {
  const [status, setStatus] = React.useState("open");
  const [reports, setReports] = React.useState<ReportOut[]>([]);
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async (nextStatus: string, nextOffset: number) => {
    setError(null);
    try {
      const rows = await apiRequest<ReportOut[]>(
        `/admin/reports?status=${nextStatus}&limit=${LIMIT}&offset=${nextOffset}`,
      );
      setReports(rows);
      setOffset(nextOffset);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void (async () => {
      await load(status, 0);
    })();
  }, [load, status]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Reports</CardTitle>
        <CardDescription>
          Shoppers report listings from WhatsApp. Resolving or dismissing needs a note, which is
          kept in the audit log.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-xs">
          <label className="text-sm">
            <span className="mb-1 block font-medium">Status</span>
            <Select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="open">Open</option>
              <option value="resolved">Resolved</option>
              <option value="dismissed">Dismissed</option>
            </Select>
          </label>
        </div>
        <ErrorBox message={error} />
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading reports…</p>
        ) : reports.length === 0 ? (
          <p className="text-sm text-muted-foreground">No reports with this status.</p>
        ) : (
          <ul className="space-y-3">
            {reports.map((report) => (
              <ReportRow key={report.id} report={report} onChanged={() => load(status, offset)} />
            ))}
          </ul>
        )}
        <Pager
          offset={offset}
          limit={LIMIT}
          count={reports.length}
          onChange={(next) => void load(status, next)}
        />
      </CardContent>
    </Card>
  );
}
