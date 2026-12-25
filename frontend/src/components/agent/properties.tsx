"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Field, Input, Select } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";
import { formatDate, label } from "@/lib/format";
import type { PropertyOut } from "@/lib/types";

const CATEGORIES = [
  "apartment",
  "duplex",
  "detached_house",
  "terraced_house",
  "land",
  "warehouse",
  "office",
  "commercial",
];
const FURNISHING = ["unfurnished", "semi_furnished", "furnished"];
const CONDITION = ["new", "renovated", "good", "needs_renovation", "under_construction"];

interface FormState {
  category: string;
  state: string;
  lga: string;
  city: string;
  neighbourhood: string;
  street_address: string;
  latitude: string;
  longitude: string;
  bedrooms: string;
  bathrooms: string;
  toilets: string;
  parking_spaces: string;
  furnishing: string;
  condition: string;
  amenities: string;
}

const EMPTY: FormState = {
  category: "apartment",
  state: "Lagos",
  lga: "",
  city: "",
  neighbourhood: "",
  street_address: "",
  latitude: "",
  longitude: "",
  bedrooms: "",
  bathrooms: "",
  toilets: "",
  parking_spaces: "",
  furnishing: "",
  condition: "",
  amenities: "",
};

function fromProperty(p: PropertyOut): FormState {
  const num = (v: number | null) => (v === null ? "" : String(v));
  return {
    category: p.category,
    state: p.location.state,
    lga: p.location.lga,
    city: p.location.city,
    neighbourhood: p.location.neighbourhood ?? "",
    street_address: p.street_address ?? "",
    latitude: num(p.latitude),
    longitude: num(p.longitude),
    bedrooms: num(p.bedrooms),
    bathrooms: num(p.bathrooms),
    toilets: num(p.toilets),
    parking_spaces: num(p.parking_spaces),
    furnishing: p.furnishing ?? "",
    condition: p.condition ?? "",
    amenities: p.amenities.join(", "),
  };
}

function optionalNumber(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

export function PropertiesSection({
  properties,
  onChanged,
}: {
  properties: PropertyOut[];
  onChanged: () => Promise<void> | void;
}) {
  const [form, setForm] = React.useState<FormState>(EMPTY);
  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = React.useState<string | null>(null);
  const [photoFor, setPhotoFor] = React.useState<string | null>(null);
  const [photoError, setPhotoError] = React.useState<string | null>(null);
  const fileRefs = React.useRef<Record<string, HTMLInputElement | null>>({});

  const set = (key: keyof FormState) => (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((prev) => ({ ...prev, [key]: event.target.value }));

  const isLand = form.category === "land";

  function payload() {
    const amenities = form.amenities
      .split(",")
      .map((a) => a.trim())
      .filter(Boolean);
    return {
      category: form.category,
      location: {
        state: form.state.trim(),
        lga: form.lga.trim(),
        city: form.city.trim(),
        neighbourhood: form.neighbourhood.trim() ? form.neighbourhood.trim() : null,
      },
      street_address: form.street_address.trim() ? form.street_address.trim() : null,
      latitude: optionalNumber(form.latitude),
      longitude: optionalNumber(form.longitude),
      bedrooms: isLand ? null : optionalNumber(form.bedrooms),
      bathrooms: isLand ? null : optionalNumber(form.bathrooms),
      toilets: isLand ? null : optionalNumber(form.toilets),
      parking_spaces: isLand ? null : optionalNumber(form.parking_spaces),
      furnishing: isLand || !form.furnishing ? null : form.furnishing,
      condition: form.condition ? form.condition : null,
      amenities,
    };
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if ((form.latitude.trim() === "") !== (form.longitude.trim() === "")) {
      setError("Latitude and longitude must be given together, or both left blank.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (editingId) {
        await apiRequest(`/properties/${editingId}`, { method: "PATCH", json: payload() });
      } else {
        await apiRequest("/properties", { method: "POST", json: payload() });
      }
      setForm(EMPTY);
      setEditingId(null);
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  function startEdit(p: PropertyOut) {
    setEditingId(p.id);
    setForm(fromProperty(p));
    setError(null);
  }

  async function remove(p: PropertyOut) {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/properties/${p.id}`, { method: "DELETE" });
      setConfirmDeleteId(null);
      if (editingId === p.id) {
        setEditingId(null);
        setForm(EMPTY);
      }
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  async function uploadPhoto(propertyId: string) {
    const input = fileRefs.current[propertyId];
    const file = input?.files?.[0];
    if (!file) {
      setPhotoError("Choose a photo first.");
      return;
    }
    setPhotoError(null);
    const formData = new FormData();
    formData.append("file", file);
    try {
      await apiRequest(`/properties/${propertyId}/images`, { method: "POST", form: formData });
      if (input) input.value = "";
      await onChanged();
    } catch (caught) {
      setPhotoError(errorText(caught));
    }
  }

  async function deleteImage(propertyId: string, imageId: string) {
    setPhotoError(null);
    try {
      await apiRequest(`/properties/${propertyId}/images/${imageId}`, { method: "DELETE" });
      await onChanged();
    } catch (caught) {
      setPhotoError(errorText(caught));
    }
  }

  async function moveImage(property: PropertyOut, index: number, direction: -1 | 1) {
    const sorted = [...property.images].sort((a, b) => a.position - b.position);
    const target = index + direction;
    if (target < 0 || target >= sorted.length) return;
    const ids = sorted.map((i) => i.id);
    [ids[index], ids[target]] = [ids[target], ids[index]];
    setPhotoError(null);
    try {
      await apiRequest(`/properties/${property.id}/images/order`, { method: "PUT", json: ids });
      await onChanged();
    } catch (caught) {
      setPhotoError(errorText(caught));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Properties</CardTitle>
        <CardDescription>
          A property is the building or land. Listings (rent, sale, lease) are priced separately
          below. The street address is private and never shown to shoppers.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <form className="space-y-4" onSubmit={(event) => void submit(event)}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Category" htmlFor="category">
              <Select id="category" value={form.category} onChange={set("category")}>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {label(c)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="State" htmlFor="state">
              <Input id="state" required value={form.state} onChange={set("state")} />
            </Field>
            <Field label="Local government area (LGA)" htmlFor="lga">
              <Input id="lga" required value={form.lga} onChange={set("lga")} />
            </Field>
            <Field label="City / town" htmlFor="city">
              <Input id="city" required value={form.city} onChange={set("city")} />
            </Field>
            <Field label="Neighbourhood (optional)" htmlFor="neighbourhood">
              <Input
                id="neighbourhood"
                value={form.neighbourhood}
                onChange={set("neighbourhood")}
              />
            </Field>
            <Field label="Street address (private, optional)" htmlFor="street_address">
              <Input
                id="street_address"
                value={form.street_address}
                onChange={set("street_address")}
              />
            </Field>
          </div>

          {!isLand ? (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Field label="Bedrooms" htmlFor="bedrooms">
                <Input
                  id="bedrooms"
                  type="number"
                  min={0}
                  max={100}
                  value={form.bedrooms}
                  onChange={set("bedrooms")}
                />
              </Field>
              <Field label="Bathrooms" htmlFor="bathrooms">
                <Input
                  id="bathrooms"
                  type="number"
                  min={0}
                  max={100}
                  value={form.bathrooms}
                  onChange={set("bathrooms")}
                />
              </Field>
              <Field label="Toilets" htmlFor="toilets">
                <Input
                  id="toilets"
                  type="number"
                  min={0}
                  max={100}
                  value={form.toilets}
                  onChange={set("toilets")}
                />
              </Field>
              <Field label="Parking spaces" htmlFor="parking_spaces">
                <Input
                  id="parking_spaces"
                  type="number"
                  min={0}
                  max={100}
                  value={form.parking_spaces}
                  onChange={set("parking_spaces")}
                />
              </Field>
              <Field label="Furnishing" htmlFor="furnishing">
                <Select id="furnishing" value={form.furnishing} onChange={set("furnishing")}>
                  <option value="">Not stated</option>
                  {FURNISHING.map((f) => (
                    <option key={f} value={f}>
                      {label(f)}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Condition" htmlFor="condition">
              <Select id="condition" value={form.condition} onChange={set("condition")}>
                <option value="">Not stated</option>
                {CONDITION.map((c) => (
                  <option key={c} value={c}>
                    {label(c)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Latitude (optional)" htmlFor="latitude">
              <Input
                id="latitude"
                type="number"
                step="any"
                value={form.latitude}
                onChange={set("latitude")}
              />
            </Field>
            <Field label="Longitude (optional)" htmlFor="longitude">
              <Input
                id="longitude"
                type="number"
                step="any"
                value={form.longitude}
                onChange={set("longitude")}
              />
            </Field>
            <Field
              label="Amenities (comma separated)"
              htmlFor="amenities"
              hint="For example: borehole, 24h power, fitted kitchen."
            >
              <Input id="amenities" value={form.amenities} onChange={set("amenities")} />
            </Field>
          </div>

          <ErrorBox message={error} />
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>
              {editingId ? "Save changes" : "Add property"}
            </Button>
            {editingId ? (
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => {
                  setEditingId(null);
                  setForm(EMPTY);
                }}
              >
                Cancel edit
              </Button>
            ) : null}
          </div>
        </form>

        <div>
          <h3 className="mb-2 text-sm font-medium">Your properties ({properties.length})</h3>
          {properties.length === 0 ? (
            <p className="text-sm text-muted-foreground">None yet. Add your first property above.</p>
          ) : (
            <ul className="space-y-3">
              {properties.map((p) => {
                const sortedImages = [...p.images].sort((a, b) => a.position - b.position);
                return (
                  <li key={p.id} className="rounded-md border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">
                        {label(p.category)} · {p.location.city}, {p.location.lga}, {p.location.state}
                      </span>
                      {p.location.neighbourhood ? (
                          <Badge variant="secondary">{p.location.neighbourhood}</Badge>
                        ) : null}
                      <span className="text-xs text-muted-foreground">
                        {p.images.length} photo{p.images.length === 1 ? "" : "s"} · added{" "}
                        {formatDate(p.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">
                      {[
                        p.bedrooms !== null ? `${p.bedrooms} bed` : null,
                        p.bathrooms !== null ? `${p.bathrooms} bath` : null,
                        p.toilets !== null ? `${p.toilets} toilet` : null,
                        p.parking_spaces !== null ? `${p.parking_spaces} parking` : null,
                        p.furnishing ? label(p.furnishing) : null,
                        p.condition ? label(p.condition) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                      {p.street_address ? ` · ${p.street_address}` : ""}
                    </p>
                    {p.amenities.length > 0 ? (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {p.amenities.map((a) => (
                          <Badge key={a} variant="outline">
                            {label(a)}
                          </Badge>
                        ))}
                      </div>
                    ) : null}

                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button variant="outline" size="sm" onClick={() => startEdit(p)}>
                        Edit
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setPhotoFor(photoFor === p.id ? null : p.id);
                          setPhotoError(null);
                        }}
                      >
                        {photoFor === p.id ? "Hide photos" : "Photos"}
                      </Button>
                      {confirmDeleteId === p.id ? (
                        <>
                          <Button
                            variant="destructive"
                            size="sm"
                            disabled={busy}
                            onClick={() => void remove(p)}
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
                          onClick={() => setConfirmDeleteId(p.id)}
                        >
                          Delete
                        </Button>
                      )}
                    </div>

                    {photoFor === p.id ? (
                      <div className="mt-4 space-y-3 border-t pt-3">
                        <ErrorBox message={photoError} />
                        {sortedImages.length === 0 ? (
                          <p className="text-sm text-muted-foreground">No photos yet.</p>
                        ) : (
                          <ul className="space-y-2">
                            {sortedImages.map((image, index) => (
                              <li key={image.id} className="flex flex-wrap items-center gap-3 text-sm">
                                {image.thumbnail_url ?? image.url ? (
                                  // Signed storage URLs expire; this page is reloaded after changes.
                                  // eslint-disable-next-line @next/next/no-img-element
                                  <img
                                    src={image.thumbnail_url ?? image.url ?? ""}
                                    alt={`Property photo ${index + 1}`}
                                    className="h-16 w-24 rounded-md object-cover"
                                  />
                                ) : (
                                  <span className="flex h-16 w-24 items-center justify-center rounded-md bg-secondary text-xs text-muted-foreground">
                                    Photo {index + 1}
                                  </span>
                                )}
                                <span className="text-muted-foreground">
                                  {image.width}×{image.height}
                                </span>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={index === 0}
                                  onClick={() => void moveImage(p, index, -1)}
                                >
                                  Earlier
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={index === sortedImages.length - 1}
                                  onClick={() => void moveImage(p, index, 1)}
                                >
                                  Later
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => void deleteImage(p.id, image.id)}
                                >
                                  Delete
                                </Button>
                              </li>
                            ))}
                          </ul>
                        )}
                        <div className="flex flex-wrap items-end gap-2">
                          <label className="text-sm">
                            <span className="mb-1 block font-medium">Add a photo</span>
                            <input
                              ref={(el) => {
                                fileRefs.current[p.id] = el;
                              }}
                              type="file"
                              accept=".jpg,.jpeg,.png"
                              className="block max-w-full text-sm file:mr-3 file:rounded-md file:border file:border-input file:bg-background file:px-3 file:py-1.5 file:text-sm file:font-medium"
                            />
                          </label>
                          <Button variant="outline" size="sm" onClick={() => void uploadPhoto(p.id)}>
                            Upload photo
                          </Button>
                        </div>
                      </div>
                    ) : null}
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
