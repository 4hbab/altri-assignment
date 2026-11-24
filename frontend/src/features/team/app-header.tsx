"use client";

import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import { ROLE_LABELS } from "@/features/auth/roles";
import { useSignOut } from "@/features/auth/use-session";
import type { Me } from "@/lib/api/types";

/**
 * The header banner (contracts.md section 5): the signed-in user's name, the team switcher (a
 * native select labelled "Team", one option per accessible team, as GET /api/me lists them) and
 * "Sign out". The placeholder shown for an unknown team is hidden from the option list and the
 * accessibility tree, so the list still has exactly one option per accessible team.
 */
export function AppHeader({ me, teamId }: { me: Me; teamId: string }) {
  const router = useRouter();
  const signOut = useSignOut();
  // On "Team not found" the URL's team is not one of the options. Select a hidden placeholder
  // instead, so that choosing any listed team (even the first) is a change and navigates.
  const known = me.teams.some((t) => t.id === teamId);

  return (
    <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-2 px-4 sm:gap-4 sm:px-6">
        <span className="flex items-center gap-2 font-semibold tracking-tight">
          <span aria-hidden="true" className="grid size-7 place-items-center rounded-md bg-primary text-xs font-bold text-primary-foreground">
            L10
          </span>
          <span className="hidden sm:inline">Level 10</span>
        </span>

        <div className="flex min-w-0 items-center gap-2">
          <label htmlFor="team-switcher" className="sr-only text-sm text-muted-foreground sm:not-sr-only">
            Team
          </label>
          <NativeSelect
            id="team-switcher"
            data-testid="team-switcher"
            value={known ? teamId : ""}
            onChange={(e) => router.push(`/teams/${encodeURIComponent(e.target.value)}`)}
            className="w-36 sm:w-44"
          >
            {!known && (
              <option value="" disabled hidden aria-hidden="true">
                Choose a team
              </option>
            )}
            {me.teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </NativeSelect>
        </div>

        <div className="ml-auto flex items-center gap-3">
          <span className="min-w-0 text-right text-sm leading-tight">
            <span className="block max-w-24 truncate font-medium sm:max-w-none">{me.name}</span>
            <span className="block truncate text-xs text-muted-foreground">{ROLE_LABELS[me.role]}</span>
          </span>
          <Button variant="outline" size="sm" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}
