import Link from "next/link";

/**
 * Shown for a team that does not exist or that the user cannot access. The two cases look the
 * same (INT-8), and no data from the requested team is rendered.
 */
export function TeamNotFound({ firstTeamId }: { firstTeamId?: string }) {
  return (
    <main className="mx-auto flex max-w-xl flex-col items-start gap-3 px-4 py-20 sm:px-6">
      <p className="text-sm font-medium text-muted-foreground">404</p>
      <h1 className="text-2xl font-semibold tracking-tight">Team not found</h1>
      <p className="text-muted-foreground">
        This team doesn&apos;t exist, or you don&apos;t have access to it. Pick one of your teams from the switcher above.
      </p>
      {firstTeamId && (
        <Link href={`/teams/${encodeURIComponent(firstTeamId)}`} className="text-sm font-medium underline underline-offset-4">
          Go to your team
        </Link>
      )}
    </main>
  );
}
