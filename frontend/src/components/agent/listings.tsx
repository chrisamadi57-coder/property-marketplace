"use client";

import * as React from "react";

import { VerificationSection } from "@/components/agent/verification";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Field, Input, Select, Textarea } from "@/components/ui/controls";
import { statusVariant } from "@/components/dashboard-shell";
import { apiRequest, errorText } from "@/lib/api";
import { formatDate, formatPrice, label } from "@/lib/format";
import type { DocumentOut, ListingOut, PropertyOut } from "@/lib/types";

const STATUSES = [
  "draft",
  "pending_review",
  "approved",
  "rejected",
  "expired",
  "rented",
  "sold",
  "leased",
  "suspended",
];
const FREQUENCIES = ["one_off", "monthly", "quarterly", "biannual", "annual"];
const CURRENCIES = ["NGN", "USD", "EUR", "GBP"];
const CLOSED_LABEL: Record<string, string> = {
  rent: "Mark rented",
  sale: "Mark sold",
  lease: "Mark leased",
};

interface FormState {
  property_id: string;
  title: string;
  description: string;
  transaction_type: string;
  price: string;
  currency: string;
  payment_frequency: string;
}

const EMPTY: FormState = {
  property_id: "",
  title: "",
  description: "",
  transaction_type: "rent",
  price: "",
  currency: "NGN",
  payment_frequency: "monthly",
};

function frequenciesFor(transactionType: string): string[] {
  if (transactionType === "sale") return ["one_off"];
  if (transactionType === "rent") return FREQUENCIES.filter((f) => f !== "one_off");
  return FREQUENCIES;
}

export function ListingsSection({
  listings,
  properties,
  documents,
  identityStatus,
  onChanged,
}: {
  listings: ListingOut[];
  properties: PropertyOut[];
  documents: DocumentOut[];
  identityStatus: string;
  onChanged: () => Promise<void> | void;
}) {
  const [form, setForm] = React.useState<FormState>(EMPTY);
  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [editForm, setEditForm] = React.useState<FormState>(EMPTY);
  const [statusFilter, setStatusFilter] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busyId, setBusyId] = React.useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = React.useState<string | null>(null);

  const set =
    (setter: React.Dispatch<React.SetStateAction<FormState>>) =>
    (key: keyof FormState) =>
    (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
      const value = event.target.value;
      setter((prev) => {
        const next = { ...prev, [key]: value };
        if (key === "transaction_type") {
          const options = frequenciesFor(value);
          if (!options.includes(next.payment_frequency)) {
            next.payment_frequency = options[0];
          }
          if (value === "sale") next.payment_frequency = "one_off";
        }
        return next;
      });
    };
  const setFormField = set(setForm);
  const setEditField = set(setEditForm);

  const propertyLabel = React.useCallback(
    (id: string) => {
      const p = properties.find((x) => x.id === id);
      return p ? `${label(p.category)} · ${p.location.city}, ${p.location.lga}` : "Property";
    },
    [properties],
  );

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusyId("create");
    setError(null);
    try {
      await apiRequest("/listings", {
        method: "POST",
        json: {
          property_id: form.property_id || properties[0]?.id,
          title: form.title.trim(),
          description: form.description.trim(),
          transaction_type: form.transaction_type,
          price: form.price,
          currency: form.currency,
          payment_frequency: form.payment_frequency,
        },
      });
      setForm((prev) => ({ ...EMPTY, property_id: prev.property_id }));
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusyId(null);
    }
  }

  async function saveEdit(event: React.FormEvent, id: string) {
    event.preventDefault();
    setBusyId(id);
    setError(null);
    try {
      await apiRequest(`/listings/${id}`, {
        method: "PATCH",
        json: {
          title: editForm.title.trim(),
          description: editForm.description.trim(),
          transaction_type: editForm.transaction_type,
          price: editForm.price,
          currency: editForm.currency,
          payment_frequency: editForm.payment_frequency,
        },
      });
      setEditingId(null);
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusyId(null);
    }
  }

  async function act(listing: ListingOut, path: string, method: "POST" | "DELETE") {
    setBusyId(listing.id);
    setError(null);
    try {
      await apiRequest(path, { method, json: method === "POST" ? {} : undefined });
      setConfirmDeleteId(null);
      if (editingId === listing.id) setEditingId(null);
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusyId(null);
    }
  }

  function startEdit(listing: ListingOut) {
    setEditingId(listing.id);
    setEditForm({
      property_id: listing.property_id,
      title: listing.title,
      description: listing.description,
      transaction_type: listing.transaction_type,
      price: listing.price,
      currency: listing.currency,
      payment_frequency: listing.payment_frequency,
    });
    setError(null);
  }

  const visible = statusFilter
    ? listings.filter((l) => l.status === statusFilter)
    : listings;

  const formFields = (
    state: FormState,
    fieldSetter: ReturnType<typeof set>,
    idPrefix: string,
  ) => (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Title" htmlFor={`${idPrefix}-title`} hint="At least 5 characters.">
        <Input
          id={`${idPrefix}-title`}
          required
          maxLength={120}
          value={state.title}
          onChange={fieldSetter("title")}
        />
      </Field>
      <Field label="Price" htmlFor={`${idPrefix}-price`}>
        <Input
          id={`${idPrefix}-price`}
          required
          type="number"
          min="0.01"
          step="0.01"
          value={state.price}
          onChange={fieldSetter("price")}
        />
      </Field>
      <Field label="I want to" htmlFor={`${idPrefix}-type`}>
        <Select
          id={`${idPrefix}-type`}
          value={state.transaction_type}
          onChange={fieldSetter("transaction_type")}
        >
          <option value="rent">Rent out</option>
          <option value="sale">Sell</option>
          <option value="lease">Lease</option>
        </Select>
      </Field>
      <Field label="Currency" htmlFor={`${idPrefix}-currency`}>
        <Select id={`${idPrefix}-currency`} value={state.currency} onChange={fieldSetter("currency")}>
          {CURRENCIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Payment frequency" htmlFor={`${idPrefix}-freq`}>
        <Select
          id={`${idPrefix}-freq`}
          value={state.payment_frequency}
          onChange={fieldSetter("payment_frequency")}
        >
          {frequenciesFor(state.transaction_type).map((f) => (
            <option key={f} value={f}>
              {label(f)}
            </option>
          ))}
        </Select>
      </Field>
      <div className="sm:col-span-2">
        <Field
          label="Description"
          htmlFor={`${idPrefix}-description`}
          hint="At least 20 characters. Say what the place is like, honestly."
        >
          <Textarea
            id={`${idPrefix}-description`}
            required
            rows={4}
            maxLength={5000}
            value={state.description}
            onChange={fieldSetter("description")}
          />
        </Field>
      </div>
    </div>
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle>Listings</CardTitle>
        <CardDescription>
          Submit a listing only when your identity is verified. An administrator then checks it
          before it becomes public. Approval is not a promise that the property was inspected.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <form className="space-y-4" onSubmit={(event) => void create(event)}>
          <Field label="Property" htmlFor="new-property">
            <Select
              id="new-property"
              required
              value={form.property_id || properties[0]?.id || ""}
              onChange={setFormField("property_id")}
            >
              <option value="">Choose a property…</option>
              {properties.map((p) => (
                <option key={p.id} value={p.id}>
                  {propertyLabel(p.id)}
                </option>
              ))}
            </Select>
          </Field>
          {properties.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Add a property above first — a listing prices a property.
            </p>
          ) : null}
          {formFields(form, setFormField, "new")}
          <Button type="submit" disabled={busyId === "create" || properties.length === 0}>
            Create draft listing
          </Button>
        </form>

        <div>
          <h3 className="mb-2 text-sm font-medium">Your listings ({visible.length})</h3>
          <div className="mb-3 max-w-xs">
            <Field label="Filter by status" htmlFor="status_filter">
              <Select
                id="status_filter"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                <option value="">All statuses</option>
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {label(s)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <ErrorBox message={error} />

          {visible.length === 0 ? (
            <p className="mt-3 text-sm text-muted-foreground">No listings match.</p>
          ) : (
            <ul className="mt-3 space-y-3">
              {visible.map((listing) => {
                const busy = busyId === listing.id;
                const authorityDocs = documents.filter(
                  (d) => d.kind === "listing_authority" && d.listing_id === listing.id,
                );
                return (
                  <li key={listing.id} className="rounded-md border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{listing.title}</span>
                      <Badge variant={statusVariant(listing.status)}>{label(listing.status)}</Badge>
                      {listing.paused ? <Badge variant="outline">Paused</Badge> : null}
                      <span className="text-sm text-muted-foreground">
                        {formatPrice(listing.currency, listing.price)} · {label(listing.payment_frequency)}{" "}
                        · {label(listing.transaction_type)}
                      </span>
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">
                      {propertyLabel(listing.property_id)}
                      {listing.published_at ? ` · published ${formatDate(listing.published_at)}` : ""}
                      {listing.expires_at ? ` · expires ${formatDate(listing.expires_at)}` : ""}
                    </p>
                    <p className="mt-1 text-sm">
                      Authority to offer this property:{" "}
                      <Badge variant={statusVariant(listing.authority_status)}>
                        {label(listing.authority_status)}
                      </Badge>
                    </p>
                    {listing.rejection_reason ? (
                      <p role="alert" className="mt-2 rounded-md bg-secondary px-3 py-2 text-sm">
                        Administrator note: {listing.rejection_reason}
                      </p>
                    ) : null}

                    <div className="mt-3 flex flex-wrap gap-2">
                      {(listing.status === "draft" || listing.status === "expired") && (
                        <Button
                          size="sm"
                          disabled={busy}
                          onClick={() => void act(listing, `/listings/${listing.id}/submit`, "POST")}
                        >
                          Submit for review
                        </Button>
                      )}
                      {(listing.status === "pending_review" || listing.status === "approved") && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() => void act(listing, `/listings/${listing.id}/withdraw`, "POST")}
                        >
                          Withdraw to draft
                        </Button>
                      )}
                      {listing.status === "approved" && !listing.paused ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() => void act(listing, `/listings/${listing.id}/pause`, "POST")}
                        >
                          Pause
                        </Button>
                      ) : null}
                      {listing.status === "approved" && listing.paused ? (
                        <Button
                          size="sm"
                          disabled={busy}
                          onClick={() => void act(listing, `/listings/${listing.id}/resume`, "POST")}
                        >
                          Resume
                        </Button>
                      ) : null}
                      {listing.status === "approved" ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() => void act(listing, `/listings/${listing.id}/close`, "POST")}
                        >
                          {CLOSED_LABEL[listing.transaction_type] ?? "Close listing"}
                        </Button>
                      ) : null}
                      <Button variant="outline" size="sm" disabled={busy} onClick={() => startEdit(listing)}>
                        Edit
                      </Button>
                      {listing.status === "draft" && !listing.published_at ? (
                        confirmDeleteId === listing.id ? (
                          <>
                            <Button
                              variant="destructive"
                              size="sm"
                              disabled={busy}
                              onClick={() => void act(listing, `/listings/${listing.id}`, "DELETE")}
                            >
                              Confirm delete
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setConfirmDeleteId(null)}>
                              Keep
                            </Button>
                          </>
                        ) : (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={busy}
                            onClick={() => setConfirmDeleteId(listing.id)}
                          >
                            Delete
                          </Button>
                        )
                      ) : null}
                    </div>

                    {listing.status === "draft" && identityStatus !== "verified" ? (
                      <p className="mt-2 text-xs text-muted-foreground">
                        Submitting needs your identity verified first — see the verification cards
                        at the top of this page.
                      </p>
                    ) : null}

                    {editingId === listing.id ? (
                      <form
                        className="mt-4 space-y-3 border-t pt-3"
                        onSubmit={(event) => void saveEdit(event, listing.id)}
                      >
                        {formFields(editForm, setEditField, "edit")}
                        <p className="text-xs text-muted-foreground">
                          Saving changes sends the listing back for review and resets this
                          listing’s authority verification.
                        </p>
                        <div className="flex gap-2">
                          <Button type="submit" size="sm" disabled={busy}>
                            Save changes
                          </Button>
                          <Button variant="ghost" size="sm" onClick={() => setEditingId(null)}>
                            Cancel
                          </Button>
                        </div>
                      </form>
                    ) : null}

                    <details className="mt-4 border-t pt-3">
                      <summary className="cursor-pointer text-sm font-medium">
                        Evidence that you may offer this property
                      </summary>
                      <div className="mt-3">
                        <VerificationSection
                          title="Listing authority"
                          description="A document showing your right to offer this property, such as a management agreement. Checked separately from your identity."
                          kind="listing_authority"
                          status={listing.authority_status}
                          documents={authorityDocs}
                          listingId={listing.id}
                          onChanged={onChanged}
                        />
                      </div>
                    </details>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
