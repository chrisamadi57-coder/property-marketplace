"use client";

import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { apiRequest, clearCsrf } from "@/lib/api";
import { label } from "@/lib/format";
import type { UserOut } from "@/lib/types";

export function statusVariant(
  status: string,
): "default" | "secondary" | "outline" | "destructive" {
  if (["verified", "approved", "active", "resolved", "accepted"].includes(status)) {
    return "default";
  }
  if (["rejected", "suspended", "dismissed"].includes(status)) return "destructive";
  if (["pending", "pending_review", "submitted", "open"].includes(status)) return "outline";
  return "secondary";
}

export function DashboardShell({
  title,
  user,
  children,
}: {
  title: string;
  user: UserOut;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [busy, setBusy] = React.useState(false);

  async function logout() {
    setBusy(true);
    try {
      await apiRequest("/auth/logout", { method: "POST" });
    } catch {
      // The session may already be gone; leaving locally is still right.
    }
    clearCsrf();
    router.replace("/login");
    router.refresh();
  }

  return (
    <main className="mx-auto min-h-screen w-full max-w-6xl px-4 py-6 sm:px-6">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{title}</h1>
          <p className="text-sm text-muted-foreground">
            {user.display_name}
            {user.email ? ` · ${user.email}` : ""} · {label(user.role)}
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => router.push("/")}>
            Home
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => void logout()}>
            Log out
          </Button>
        </div>
      </header>
      {children}
    </main>
  );
}
