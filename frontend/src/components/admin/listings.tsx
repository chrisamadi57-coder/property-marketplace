"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Input, Pager, Select } from "@/components/ui/controls";
import { statusVariant } from "@/components/dashboard-shell";
import { apiRequest, errorText } from "@/lib/api";
import { formatDate, formatPrice, label, shortId } from "@/lib/format";
import type { ListingOut } from "@/lib/types";

const LIMIT = 20;
const STATUSES = [
  "pending_review",
  "approved",
  "draft",
  "rejected",
  "suspended",
  "expired",
  "rented",
  "sold",
  "leased",
];

function ListingRow({ listing, onChanged }: { listing: ListingOut; onChanged: () => Promise<void> }) {
  const [reason, setReason] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  async function act(path: string, body: Record<string, unknown>) {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(path, { method: "POST", json: body });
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
        <span className="font-medium">{listing.title}</span>
        <Badge variant={statusVariant(listing.status)}>{label(listing.status)}</Badge>
        {listing.paused ? <Badge variant="outline">Paused</Badge> : null}
        <span className="text-sm text-muted-foreground">
          {formatPrice(listing.currency, listing.price)} · {label(listing.transaction_type)} ·{" "}
          {label(listing.payment_frequency)}
        </span>
      </div>
      <p className="mt-1 text-sm text-muted-foreground">
        Version {listing.version} · provider {shortId(listing.provider_id)} · authority{" "}
        {label(listing.authority_status)} · updated {formatDate(listing.updated_at)}
        {listing.published_at ? ` · published ${formatDate(listing.published_at)}` : ""}
        {listing.expires_at ? ` · expires ${formatDate(listing.expires_at)}` : ""}
      </p>
      {listing.rejection_reason ? (
        <p className="mt-1 text-sm">Administrator note: {listing.rejection_reason}</p>
      ) : null}

      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="min-w-52 flex-1 text-sm">
          <span className="mb-1 block font-medium">Reason</span>
          <Input
            aria-label={`Reason for ${listing.title}`}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="Required to reject or suspend"
          />
        </label>
        {listing.status === "pending_review" ? (
          <>
            <Button
              size="sm"
              disabled={busy}
              onClick={() =>
                void act(`/admin/listings/${listing.id}/approve`, {
                  version: listing.version,
                  reason: reason.trim() ? reason.trim() : null,
                })
              }
            >
              Approve
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={busy || reason.trim().length < 3}
              onClick={() =>
                void act(`/admin/listings/${listing.id}/reject`, {
                  version: listing.version,
                  reason: reason.trim(),
                })
              }
            >
              Reject
            </Button>
          </>
        ) : null}
        {listing.status === "approved" ? (
          <Button
            variant="destructive"
            size="sm"
            disabled={busy || reason.trim().length < 3}
            onClick={() =>
              void act(`/admin/listings/${listing.id}/suspend`, { reason: reason.trim() })
            }
          >
            Suspend
          </Button>
        ) : null}
        {listing.status === "suspended" ? (
          <Button
            size="sm"
            disabled={busy || reason.trim().length < 3}
            onClick={() =>
              void act(`/admin/listings/${listing.id}/reinstate`, { reason: reason.trim() })
            }
          >
            Reinstate
          </Button>
        ) : null}
      </div>
      <ErrorBox message={error} />
    </li>
  );
}

export function AdminListings() {
  const [status, setStatus] = React.useState("pending_review");
  const [listings, setListings] = React.useState<ListingOut[]>([]);
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async (nextStatus: string, nextOffset: number) => {
    setError(null);
    try {
      const rows = await apiRequest<ListingOut[]>(
        `/admin/listings?status=${nextStatus}&limit=${LIMIT}&offset=${nextOffset}`,
      );
      setListings(rows);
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

  const needsReview = status === "pending_review";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Listings</CardTitle>
        <CardDescription>
          {needsReview
            ? "Listings waiting for approval. Approval uses the version shown — if the listing changed while you looked, approve is refused."
            : "Every listing in the chosen state. Decisions are recorded in the audit log."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-xs">
          <label className="text-sm">
            <span className="mb-1 block font-medium">Status</span>
            <Select value={status} onChange={(event) => setStatus(event.target.value)}>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </Select>
          </label>
        </div>
        <ErrorBox message={error} />
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading listings…</p>
        ) : listings.length === 0 ? (
          <p className="text-sm text-muted-foreground">No listings with this status.</p>
        ) : (
          <ul className="space-y-3">
            {listings.map((listing) => (
              <ListingRow
                key={listing.id}
                listing={listing}
                onChanged={() => load(status, offset)}
              />
            ))}
          </ul>
        )}
        <Pager
          offset={offset}
          limit={LIMIT}
          count={listings.length}
          onChange={(next) => void load(status, next)}
        />
      </CardContent>
    </Card>
  );
}
