"use client";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";

import { ROLE_LABELS } from "./roles";
import { useSignIn, useUsers } from "./use-session";

/** `/`: the seeded user switcher (AUTH-1). One button per user, named by the user's name. */
export function SignInPage() {
  const users = useUsers();
  const signIn = useSignIn();
  const me = signIn.data;

  return (
    <main className="flex min-h-screen items-center justify-center bg-muted/40 px-4 py-12">
      <div className="w-full max-w-md rounded-xl border bg-card p-8 shadow-sm">
        <p className="text-xs font-semibold tracking-widest text-muted-foreground uppercase">Level 10</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-1 text-sm text-muted-foreground">Choose who you are. This demo has no passwords.</p>

        {users.isPending && <p className="mt-6 text-sm text-muted-foreground">Loading people…</p>}
        {users.isError && <ErrorAlert className="mt-6" message={errorMessage(users.error)} />}
        {signIn.isError && <ErrorAlert className="mt-6" message={errorMessage(signIn.error)} />}
        {me && me.teams.length === 0 && (
          <ErrorAlert className="mt-6" message={`${me.name} is not a member of any team yet.`} />
        )}

        {users.data && (
          <ul className="mt-6 flex flex-col gap-2">
            {users.data.map((user) => (
              <li key={user.id}>
                <Button
                  variant="outline"
                  aria-label={user.name}
                  className="h-auto w-full justify-between px-4 py-3"
                  disabled={signIn.isPending}
                  onClick={() => signIn.mutate(user.id)}
                >
                  <span className="font-medium">{user.name}</span>
                  <span className="text-xs text-muted-foreground">{ROLE_LABELS[user.role]}</span>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </main>
  );
}
