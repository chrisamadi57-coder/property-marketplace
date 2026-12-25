"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Input, Pager, Select } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";
import { formatBytes, formatDate, label, shortId } from "@/lib/format";
import type { VerificationItem } from "@/lib/types";

const LIMIT = 20;
const KINDS = [
  { value: "identity", label: "Identity" },
  { value: "business", label: "Business" },
  { value: "listing_authority", label: "Listing authority" },
] as const;

type Decision = "verify" | "reject" | "suspend";

function VerificationCard({
  item,
  kind,
  onChanged,
}: {
  item: VerificationItem;
  kind: string;
  onChanged: () => Promise<void>;
}) {
  const [checked, setChecked] = React.useState<Set<string>>(new Set());
  const [reason, setReason] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const submitted = item.documents;
  const allChecked = submitted.length > 0 && submitted.every((d) => checked.has(d.id));

  function toggle(id: string) {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function decide(decision: Decision) {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(
        `/admin/verifications/${kind}/${item.subject_id}/${decision}`,
        {
          method: "POST",
          json: {
            reason: reason.trim() ? reason.trim() : null,
            document_ids:
              decision === "verify" || decision === "reject" ? [...checked] : [],
          },
        },
      );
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
        <span className="font-medium">{item.name}</span>
        <Badge variant="outline">{label(kind)}</Badge>
        {item.business_name ? (
          <span className="text-sm text-muted-foreground">{item.business_name}</span>
        ) : null}
        <span className="text-xs text-muted-foreground">subject {shortId(item.subject_id)}</span>
      </div>

      {submitted.length === 0 ? (
        <p className="mt-2 text-sm text-muted-foreground">No submitted documents.</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {submitted.map((doc) => (
            <li key={doc.id} className="flex flex-wrap items-center gap-2 text-sm">
              <input
                type="checkbox"
                id={`doc-${doc.id}`}
                checked={checked.has(doc.id)}
                onChange={() => toggle(doc.id)}
              />
              <label htmlFor={`doc-${doc.id}`}>
                {doc.mime.split("/")[1]?.toUpperCase() ?? "File"} · {formatBytes(doc.size_bytes)} ·{" "}
                {formatDate(doc.created_at)} · {label(doc.status)}
              </label>
              <a
                href={`/api/v1/verification/documents/${doc.id}/content`}
                target="_blank"
                rel="noreferrer"
                className="font-medium underline"
              >
                View document
              </a>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="min-w-52 flex-1 text-sm">
          <span className="mb-1 block font-medium">Reason</span>
          <Input
            aria-label="Reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="Required to reject or suspend"
          />
        </label>
        <Button size="sm" disabled={busy || !allChecked} onClick={() => void decide("verify")}>
          Verify
        </Button>
        <Button
          variant="destructive"
          size="sm"
          disabled={busy || !allChecked || reason.trim().length < 3}
          onClick={() => void decide("reject")}
        >
          Reject
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={busy || reason.trim().length < 3}
          onClick={() => void decide("suspend")}
        >
          Suspend
        </Button>
      </div>
      {submitted.length > 0 && !allChecked ? (
        <p className="mt-1 text-xs text-muted-foreground">
          Tick every document you reviewed — verify and reject record exactly those.
        </p>
      ) : null}
      <ErrorBox message={error} />
    </li>
  );
}

export function AdminVerifications() {
  const [kind, setKind] = React.useState<string>("identity");
  const [items, setItems] = React.useState<VerificationItem[]>([]);
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async (nextKind: string, nextOffset: number) => {
    setError(null);
    try {
      const rows = await apiRequest<VerificationItem[]>(
        `/admin/verifications?kind=${nextKind}&limit=${LIMIT}&offset=${nextOffset}`,
      );
      setItems(rows);
      setOffset(nextOffset);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void (async () => {
      await load(kind, 0);
    })();
  }, [kind, load]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Verifications</CardTitle>
        <CardDescription>
          Only applications waiting for a decision are shown, oldest first. Opening a document is
          recorded in the audit log.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-xs">
          <label className="text-sm">
            <span className="mb-1 block font-medium">Kind</span>
            <Select value={kind} onChange={(event) => setKind(event.target.value)}>
              {KINDS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </Select>
          </label>
        </div>
        <ErrorBox message={error} />
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading verification queue…</p>
        ) : items.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing waiting for this kind.</p>
        ) : (
          <ul className="space-y-3">
            {items.map((item) => (
              <VerificationCard
                key={`${item.kind}-${item.subject_id}`}
                item={item}
                kind={kind}
                onChanged={() => load(kind, offset)}
              />
            ))}
          </ul>
        )}
        <Pager
          offset={offset}
          limit={LIMIT}
          count={items.length}
          onChange={(next) => void load(kind, next)}
        />
      </CardContent>
    </Card>
  );
}
