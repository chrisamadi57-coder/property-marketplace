"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox } from "@/components/ui/controls";
import { statusVariant } from "@/components/dashboard-shell";
import { apiRequest, errorText } from "@/lib/api";
import { formatBytes, formatDate, label } from "@/lib/format";
import type { DocumentOut } from "@/lib/types";

interface VerificationSectionProps {
  title: string;
  description: string;
  kind: string;
  status: string;
  documents: DocumentOut[];
  listingId?: string;
  onChanged: () => Promise<void> | void;
}

/**
 * One verification subject: identity, business, or one listing's authority.
 * The three are separate facts; none of them means a property was inspected.
 */
export function VerificationSection({
  title,
  description,
  kind,
  status,
  documents,
  listingId,
  onChanged,
}: VerificationSectionProps) {
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = React.useState<string | null>(null);
  const fileRef = React.useRef<HTMLInputElement>(null);

  const query = listingId ? `?listing_id=${encodeURIComponent(listingId)}` : "";

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  async function upload(event: React.FormEvent) {
    event.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) {
      setError("Choose a file first: a PDF, JPG or PNG.");
      return;
    }
    const form = new FormData();
    form.append("file", file);
    await run(() =>
      apiRequest(`/verification/documents?kind=${kind}${query}`, { method: "POST", form }),
    );
    if (fileRef.current) fileRef.current.value = "";
  }

  const canSubmit = status === "unverified" || status === "rejected";
  const canWithdraw = status === "pending";
  const canUpload = status !== "pending" && status !== "suspended";

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>{title}</CardTitle>
          <Badge variant={statusVariant(status)}>{label(status)}</Badge>
        </div>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {documents.length === 0 ? (
          <p className="text-sm text-muted-foreground">No documents yet.</p>
        ) : (
          <ul className="divide-y">
            {documents.map((doc) => (
              <li key={doc.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <span className="font-medium">{doc.mime.split("/")[1]?.toUpperCase() ?? "File"}</span>
                <span className="text-muted-foreground">
                  {formatBytes(doc.size_bytes)} · {formatDate(doc.created_at)}
                </span>
                <Badge variant={statusVariant(doc.status)}>{label(doc.status)}</Badge>
                {doc.review_note ? (
                  <span className="text-muted-foreground">“{doc.review_note}”</span>
                ) : null}
                {doc.status === "submitted" && status !== "pending" ? (
                  confirmDeleteId === doc.id ? (
                    <>
                      <Button
                        variant="destructive"
                        size="sm"
                        disabled={busy}
                        onClick={() =>
                          void run(() =>
                            apiRequest(`/verification/documents/${doc.id}`, { method: "DELETE" }),
                          )
                        }
                      >
                        Confirm delete
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setConfirmDeleteId(null)}
                      >
                        Keep
                      </Button>
                    </>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      onClick={() => setConfirmDeleteId(doc.id)}
                    >
                      Delete
                    </Button>
                  )
                ) : null}
              </li>
            ))}
          </ul>
        )}

        {status === "pending" ? (
          <p className="text-sm text-muted-foreground">
            With an administrator now. Withdraw the submission if you need to change documents.
          </p>
        ) : null}
        {status === "suspended" ? (
          <p className="text-sm text-muted-foreground">
            Suspended by an administrator. Contact us to resolve this.
          </p>
        ) : null}

        <div className="flex flex-wrap gap-2">
          {canSubmit ? (
            <Button
              size="sm"
              disabled={busy || documents.length === 0}
              onClick={() =>
                void run(() =>
                  apiRequest(`/verification/${kind}/submit${query}`, { method: "POST", json: {} }),
                )
              }
            >
              Submit for review
            </Button>
          ) : null}
          {canWithdraw ? (
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() =>
                void run(() =>
                  apiRequest(`/verification/${kind}/withdraw${query}`, { method: "POST", json: {} }),
                )
              }
            >
              Withdraw
            </Button>
          ) : null}
        </div>

        {canUpload ? (
          <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => void upload(event)}>
            <label className="text-sm">
              <span className="mb-1 block font-medium">Add a document</span>
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.jpg,.jpeg,.png"
                className="block max-w-full text-sm file:mr-3 file:rounded-md file:border file:border-input file:bg-background file:px-3 file:py-1.5 file:text-sm file:font-medium"
              />
            </label>
            <Button type="submit" variant="outline" size="sm" disabled={busy}>
              Upload
            </Button>
          </form>
        ) : null}

        <p className="text-xs text-muted-foreground">
          PDF, JPG or PNG. Uploading does not submit anything — use “Submit for review” when
          ready.
        </p>
        <ErrorBox message={error} />
      </CardContent>
    </Card>
  );
}
