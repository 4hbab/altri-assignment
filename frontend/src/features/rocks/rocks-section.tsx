"use client";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { useTeamContext } from "@/features/team/team-context";
import { errorMessage } from "@/lib/api/client";

import { RockRow } from "./rock-row";
import { useRocks } from "./use-rocks";

/** The Rocks section (RK-1): this quarter's Rocks, read-only. */
export function RocksSection() {
  const { teamId } = useTeamContext();
  const rocks = useRocks(teamId);
  const quarter = rocks.data?.[0]?.quarter;
  return (
    <SectionCard title="Rocks" description={quarter ? `Quarterly priorities for ${quarter}` : "Quarterly priorities"}>
      {rocks.isPending && <p className="text-sm text-muted-foreground">Loading Rocks…</p>}
      {rocks.isError && <ErrorAlert message={errorMessage(rocks.error)} />}
      {rocks.data && (
        <ul data-testid="rocks-list" aria-label="Rocks" className="divide-y rounded-lg border">
          {rocks.data.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground">No Rocks this quarter.</li>
          )}
          {rocks.data.map((rock) => (
            <RockRow key={rock.id} rock={rock} />
          ))}
        </ul>
      )}
    </SectionCard>
  );
}
