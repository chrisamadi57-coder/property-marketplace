"use client";

import { useRouter } from "next/navigation";
import * as React from "react";

import { AdminAudit } from "@/components/admin/audit";
import { AdminListings } from "@/components/admin/listings";
import { AdminReports } from "@/components/admin/reports";
import { AdminUsers } from "@/components/admin/users";
import { AdminVerifications } from "@/components/admin/verifications";
import { DashboardShell } from "@/components/dashboard-shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ApiError, apiRequest, errorText } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { AuthResponse, UserOut } from "@/lib/types";

const TABS = [
  { value: "users", label: "Users" },
  { value: "verifications", label: "Verifications" },
  { value: "listings", label: "Listings" },
  { value: "reports", label: "Reports" },
  { value: "audit", label: "Audit logs" },
] as const;

type Tab = (typeof TABS)[number]["value"];

export default function AdminPage() {
  const router = useRouter();
  const [user, setUser] = React.useState<UserOut | null>(null);
  const [forbidden, setForbidden] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [tab, setTab] = React.useState<Tab>("verifications");

  React.useEffect(() => {
    void (async () => {
      try {
        const auth = await apiRequest<AuthResponse>("/auth/me");
        if (auth.user.role !== "admin") {
          setForbidden(true);
          setUser(auth.user);
          return;
        }
        setUser(auth.user);
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          router.replace("/login?next=/admin");
          return;
        }
        setError(errorText(caught));
      } finally {
        setLoading(false);
      }
    })();
  }, [router]);

  if (loading) {
    return (
      <main className="mx-auto max-w-6xl px-4 py-6">
        <p className="text-muted-foreground">Loading the admin dashboard…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main className="mx-auto max-w-xl px-4 py-6">
        <p role="alert" className="text-destructive">
          {error ?? "Could not load the admin dashboard."}
        </p>
      </main>
    );
  }

  if (forbidden) {
    return (
      <DashboardShell title="Admin dashboard" user={user}>
        <Card>
          <CardContent className="space-y-3 pt-4">
            <p role="alert">
              Administrators only. This account is a {user.role} account, so it cannot open the
              admin dashboard.
            </p>
            <Button variant="outline" onClick={() => router.push("/agent")}>
              Go to agent dashboard
            </Button>
          </CardContent>
        </Card>
      </DashboardShell>
    );
  }

  return (
    <DashboardShell title="Admin dashboard" user={user}>
      <div className="space-y-4">
        <nav aria-label="Admin sections" className="flex flex-wrap gap-2">
          {TABS.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-current={tab === item.value ? "page" : undefined}
              onClick={() => setTab(item.value)}
              className={cn(
                "inline-flex h-9 items-center rounded-md border px-4 text-sm font-medium",
                tab === item.value
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-input bg-background hover:bg-secondary",
              )}
            >
              {item.label}
            </button>
          ))}
        </nav>
        {tab === "users" ? <AdminUsers /> : null}
        {tab === "verifications" ? <AdminVerifications /> : null}
        {tab === "listings" ? <AdminListings /> : null}
        {tab === "reports" ? <AdminReports /> : null}
        {tab === "audit" ? <AdminAudit /> : null}
      </div>
    </DashboardShell>
  );
}
