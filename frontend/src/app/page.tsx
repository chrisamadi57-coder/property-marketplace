import { connection } from "next/server";
import Link from "next/link";
import { Suspense } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { getBackendHealth, type Status } from "@/lib/backend-health";

const SERVICES = [
  ["api", "API"],
  ["database", "PostgreSQL"],
  ["redis", "Redis"],
] as const;

function Row({ label, status }: { label: string; status: Status | "checking" }) {
  return (
    <li className="flex items-center justify-between py-2">
      <span>{label}</span>
      <Badge
        data-testid={status === "checking" ? undefined : `status-${label}`}
        variant={status === "ok" ? "default" : status === "checking" ? "outline" : "destructive"}
      >
        {status === "ok" ? "Operational" : status === "checking" ? "Checking" : "Unavailable"}
      </Badge>
    </li>
  );
}

async function ServiceStatus() {
  await connection(); // evaluate per request, never at build time
  const health = await getBackendHealth();
  return (
    <ul className="divide-y">
      {SERVICES.map(([key, label]) => (
        <Row key={key} label={label} status={health[key]} />
      ))}
    </ul>
  );
}

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 p-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold">Property Marketplace</h1>
        <p className="text-muted-foreground">
          Shoppers use WhatsApp. Agents list property here; administrators moderate it.
        </p>
      </header>
      <Card>
        <CardHeader>
          <CardTitle>System status</CardTitle>
          <CardDescription>Checked when this page loads.</CardDescription>
        </CardHeader>
        <CardContent>
          <Suspense
            fallback={
              <ul className="divide-y">
                {SERVICES.map(([key, label]) => (
                  <Row key={key} label={label} status="checking" />
                ))}
              </ul>
            }
          >
            <ServiceStatus />
          </Suspense>
        </CardContent>
      </Card>
      <nav aria-label="Dashboards" className="flex flex-wrap justify-center gap-x-5 gap-y-2 text-sm">
        <Link href="/agent" className="font-medium underline">
          Agent dashboard
        </Link>
        <Link href="/admin" className="font-medium underline">
          Admin dashboard
        </Link>
        <Link href="/login" className="font-medium underline">
          Log in
        </Link>
        <Link href="/register" className="font-medium underline">
          Create an agent account
        </Link>
      </nav>
    </main>
  );
}
