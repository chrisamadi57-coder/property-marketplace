"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { ListingsSection } from "@/components/agent/listings";
import { ProfileCard } from "@/components/agent/profile";
import { PropertiesSection } from "@/components/agent/properties";
import { VerificationSection } from "@/components/agent/verification";
import { DashboardShell } from "@/components/dashboard-shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ApiError, apiRequest, errorText } from "@/lib/api";
import type {
  AgentOut,
  AuthResponse,
  DocumentOut,
  ListingOut,
  PropertyOut,
  UserOut,
} from "@/lib/types";

export default function AgentPage() {
  const router = useRouter();
  const [user, setUser] = React.useState<UserOut | null>(null);
  const [agent, setAgent] = React.useState<AgentOut | null>(null);
  const [documents, setDocuments] = React.useState<DocumentOut[]>([]);
  const [properties, setProperties] = React.useState<PropertyOut[]>([]);
  const [listings, setListings] = React.useState<ListingOut[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [gate, setGate] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const loadAll = React.useCallback(async () => {
    const auth = await apiRequest<AuthResponse>("/auth/me");
    setUser(auth.user);
    if (auth.user.role === "admin") {
      setGate("admin");
      return;
    }
    if (auth.user.role !== "owner" && auth.user.role !== "agent") {
      setGate("seeker");
      return;
    }
    setGate(null);
    const [me, docs, props, lists] = await Promise.all([
      apiRequest<AgentOut>("/agents/me"),
      apiRequest<DocumentOut[]>("/verification/documents"),
      apiRequest<PropertyOut[]>("/properties?limit=100"),
      apiRequest<ListingOut[]>("/listings?limit=100"),
    ]);
    setAgent(me);
    setDocuments(docs);
    setProperties(props);
    setListings(lists);
  }, []);

  React.useEffect(() => {
    void (async () => {
      try {
        await loadAll();
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          router.replace("/login?next=/agent");
          return;
        }
        setError(errorText(caught));
      } finally {
        setLoading(false);
      }
    })();
  }, [loadAll, router]);

  if (loading) {
    return (
      <main className="mx-auto max-w-6xl px-4 py-6">
        <p className="text-muted-foreground">Loading your dashboard…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main className="mx-auto max-w-xl px-4 py-6">
        <p role="alert" className="text-destructive">
          {error ?? "Could not load your dashboard."}
        </p>
      </main>
    );
  }

  if (gate === "seeker") {
    return (
      <DashboardShell title="Agent dashboard" user={user}>
        <Card>
          <CardContent className="space-y-3 pt-4">
            <p>
              This account is a shopper (seeker) account, so there is nothing to list here.
              Shoppers search and save homes on WhatsApp.
            </p>
            <Button variant="outline" onClick={() => router.push("/")}>
              Go home
            </Button>
          </CardContent>
        </Card>
      </DashboardShell>
    );
  }

  if (gate === "admin") {
    return (
      <DashboardShell title="Agent dashboard" user={user}>
        <Card>
          <CardContent className="space-y-3 pt-4">
            <p>You are signed in as an administrator.</p>
            <Link href="/admin" className="font-medium underline">
              Open the admin dashboard
            </Link>
          </CardContent>
        </Card>
      </DashboardShell>
    );
  }

  if (!agent) {
    return (
      <DashboardShell title="Agent dashboard" user={user}>
        <p role="alert" className="text-destructive">
          {error ?? "Could not load your profile."}
        </p>
        <Button variant="outline" className="mt-3" onClick={() => void loadAll().catch(() => {})}>
          Retry
        </Button>
        <Link href="/" className="ml-3 text-sm underline">
          Home
        </Link>
      </DashboardShell>
    );
  }

  const identityDocs = documents.filter((d) => d.kind === "identity" && !d.listing_id);
  const businessDocs = documents.filter((d) => d.kind === "business" && !d.listing_id);

  return (
    <DashboardShell title="Agent dashboard" user={user}>
      <div className="space-y-6">
        <ProfileCard key={agent.business_name ?? ""} agent={agent} onChanged={loadAll} />
        <section id="verification" className="space-y-6">
          <VerificationSection
            title="Identity verification"
            description="A document proving who you are, such as a passport or driver's licence. Required before any listing can be submitted."
            kind="identity"
            status={agent.identity_status}
            documents={identityDocs}
            onChanged={loadAll}
          />
          <VerificationSection
            title="Business verification"
            description="For agents: evidence of your business. Owners may skip this, but a verified business is shown on your listings."
            kind="business"
            status={agent.business_status}
            documents={businessDocs}
            onChanged={loadAll}
          />
        </section>
        <PropertiesSection properties={properties} onChanged={loadAll} />
        <ListingsSection
          listings={listings}
          properties={properties}
          documents={documents}
          identityStatus={agent.identity_status}
          onChanged={loadAll}
        />
      </div>
    </DashboardShell>
  );
}
