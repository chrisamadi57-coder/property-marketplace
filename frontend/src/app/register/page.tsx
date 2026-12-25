"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Field, Input, Select } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [displayName, setDisplayName] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [role, setRole] = React.useState<"owner" | "agent">("agent");
  const [businessName, setBusinessName] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await apiRequest("/auth/register", {
        method: "POST",
        json: {
          email,
          password,
          display_name: displayName,
          role,
          business_name: businessName.trim() ? businessName.trim() : null,
        },
      });
      // Registration does not start a session, so log in straight away.
      await apiRequest("/auth/login", { method: "POST", json: { email, password } });
      router.replace("/agent");
      router.refresh();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 p-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold">Property Marketplace</h1>
        <p className="text-muted-foreground">Create an account to list property.</p>
      </header>
      <Card>
        <CardHeader>
          <CardTitle>Create account</CardTitle>
          <CardDescription>
            You will need verified identity before a listing can go public.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={(event) => void submit(event)}>
            <Field label="Your name" htmlFor="display_name">
              <Input
                id="display_name"
                autoComplete="name"
                required
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
              />
            </Field>
            <Field label="Email" htmlFor="email">
              <Input
                id="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </Field>
            <Field
              label="Password"
              htmlFor="password"
              hint="At least 12 characters."
            >
              <Input
                id="password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </Field>
            <Field label="I am a" htmlFor="role">
              <Select
                id="role"
                value={role}
                onChange={(event) => setRole(event.target.value as "owner" | "agent")}
              >
                <option value="agent">Agent</option>
                <option value="owner">Property owner</option>
              </Select>
            </Field>
            <Field
              label="Business name (optional)"
              htmlFor="business_name"
              hint="Needed if you want your business verified."
            >
              <Input
                id="business_name"
                value={businessName}
                onChange={(event) => setBusinessName(event.target.value)}
              />
            </Field>
            <ErrorBox message={error} />
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? "Creating account…" : "Create account"}
            </Button>
          </form>
          <p className="mt-4 text-sm text-muted-foreground">
            Already have an account?{" "}
            <Link href="/login" className="font-medium text-foreground underline">
              Log in
            </Link>
          </p>
        </CardContent>
      </Card>
    </main>
  );
}
