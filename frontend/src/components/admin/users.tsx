"use client";

import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Input, Pager } from "@/components/ui/controls";
import { apiRequest, errorText } from "@/lib/api";
import { formatDate, label } from "@/lib/format";
import type { UserOut } from "@/lib/types";

const LIMIT = 20;

function UserRow({ user, onChanged }: { user: UserOut; onChanged: () => Promise<void> }) {
  const [reason, setReason] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const suspended = user.status === "suspended";

  async function act(action: "suspend" | "reactivate") {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/admin/users/${user.id}/${action}`, {
        method: "POST",
        json: { reason: reason.trim() },
      });
      setReason("");
      await onChanged();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{user.display_name}</span>
        <Badge variant={suspended ? "destructive" : "default"}>{label(user.status)}</Badge>
        <Badge variant="outline">{label(user.role)}</Badge>
        <span className="text-sm text-muted-foreground">
          {user.email ?? user.phone_e164 ?? "WhatsApp user"} · joined {formatDate(user.created_at)}
        </span>
      </div>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="min-w-52 flex-1 text-sm">
          <span className="mb-1 block font-medium">Reason (required, at least 3 characters)</span>
          <Input
            aria-label={`Reason for ${user.display_name}`}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        {!suspended ? (
          <Button
            variant="destructive"
            size="sm"
            disabled={busy || reason.trim().length < 3}
            onClick={() => void act("suspend")}
          >
            Suspend
          </Button>
        ) : (
          <Button
            size="sm"
            disabled={busy || reason.trim().length < 3}
            onClick={() => void act("reactivate")}
          >
            Reactivate
          </Button>
        )}
      </div>
      <ErrorBox message={error} />
    </li>
  );
}

export function AdminUsers() {
  const [users, setUsers] = React.useState<UserOut[]>([]);
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async (nextOffset: number) => {
    setError(null);
    try {
      const rows = await apiRequest<UserOut[]>(
        `/admin/users?limit=${LIMIT}&offset=${nextOffset}`,
      );
      setUsers(rows);
      setOffset(nextOffset);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void (async () => {
      await load(0);
    })();
  }, [load]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Users</CardTitle>
        <CardDescription>
          Suspending an account blocks sign-in immediately and is recorded in the audit log.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <ErrorBox message={error} />
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading users…</p>
        ) : users.length === 0 ? (
          <p className="text-sm text-muted-foreground">No users on this page.</p>
        ) : (
          <ul className="divide-y">
            {users.map((user) => (
              <UserRow key={user.id} user={user} onChanged={() => load(offset)} />
            ))}
          </ul>
        )}
        <Pager
          offset={offset}
          limit={LIMIT}
          count={users.length}
          onChange={(next) => void load(next)}
        />
      </CardContent>
    </Card>
  );
}
