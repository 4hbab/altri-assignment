"use client";

import { useState } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { STATUS_CELL_CLASSES, STATUS_GLYPHS, STATUS_LABELS } from "@/components/common/status";
import { outcomeMessage, useIssueHighlight } from "@/features/issues/issue-highlight";
import { useTeamContext } from "@/features/team/team-context";
import { errorMessage } from "@/lib/api/client";
import type { PlainDate, Status } from "@/lib/api/types";
import { weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

import { cellValue } from "./expected-score";
import { parseScoreInput } from "./parse-score";
import { ScorecardTable, type CellKey } from "./scorecard-table";
import { useMakeIssue, useScorecard, useUpdateScore } from "./use-scorecard";

/**
 * The Scorecard section, used on the team page and in the meeting's Scorecard step (MT-10).
 * In the meeting, `highlightWeek` is the meeting's Scorecard week (the last closed week).
 */
export function ScorecardSection({ highlightWeek }: { highlightWeek?: PlainDate }) {
  const { teamId, canWrite } = useTeamContext();
  const scorecard = useScorecard(teamId);
  const updateScore = useUpdateScore(teamId);
  const makeIssue = useMakeIssue(teamId);
  const { outcome, setOutcome } = useIssueHighlight();
  // The open editor, with the value the cell showed when editing started: the save sends it as
  // `expected`, so a score someone else saved meanwhile is refused (409), not overwritten (INT-21).
  const [editing, setEditing] = useState<(CellKey & { seen: number | null }) | null>(null);
  const [inputError, setInputError] = useState<string | null>(null);

  const save = (key: CellKey, raw: string) => {
    // Only the editor that was opened knows what the user saw; never substitute the (possibly newer) cache.
    const seen = editing?.measurableId === key.measurableId && editing.week === key.week ? editing.seen : undefined;
    setEditing(null);
    const parsed = parseScoreInput(raw);
    if (!parsed.ok) {
      setInputError("Enter a plain number such as 12 or 4.5 (no exponents or separators), or leave the box empty to clear the score.");
      return;
    }
    setInputError(null);
    updateScore.mutate({ ...key, value: parsed.value, seen });
  };

  const error =
    inputError ??
    (updateScore.isError ? errorMessage(updateScore.error) : null) ??
    (makeIssue.isError ? errorMessage(makeIssue.error) : null);
  const dismissError = () => {
    setInputError(null);
    updateScore.reset();
    makeIssue.reset();
  };

  const data = scorecard.data;
  return (
    <SectionCard
      title="Scorecard"
      description={
        data
          ? highlightWeek
            ? `Reviewing the week of ${weekLabel(highlightWeek)}. Current week: ${weekLabel(data.current_week)}.`
            : `13 weeks, ending with the current week of ${weekLabel(data.current_week)}.`
          : undefined
      }
      actions={<StatusLegend />}
    >
      <div className="flex flex-col gap-3">
        {error && <ErrorAlert message={error} onDismiss={dismissError} />}
        <div role="status" aria-live="polite">
          {outcome && (
            <div className="flex items-center gap-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950">
              <p className="flex-1">{outcomeMessage(outcome)}</p>
              <button
                type="button"
                onClick={() => setOutcome(null)}
                className="text-xs font-medium underline-offset-2 hover:underline"
              >
                Dismiss
              </button>
            </div>
          )}
        </div>
        {scorecard.isPending && <p className="text-sm text-muted-foreground">Loading the Scorecard…</p>}
        {scorecard.isError && <ErrorAlert message={errorMessage(scorecard.error)} />}
        {data && (
          <ScorecardTable
            scorecard={data}
            editable={canWrite}
            highlightWeek={highlightWeek}
            editing={editing}
            pendingIssueKey={makeIssue.isPending ? (makeIssue.variables ?? null) : null}
            onStartEdit={(key) => {
              setEditing({ ...key, seen: cellValue(data, key) });
            }}
            onSave={save}
            onCancel={() => setEditing(null)}
            onMakeIssue={(key) => makeIssue.mutate(key)}
          />
        )}
        {canWrite && data && (
          <p className="text-xs text-muted-foreground">
            Click a cell to enter a score; press Enter to save or Escape to cancel. Use the flag on an off-track week to
            make it an Issue.
          </p>
        )}
      </div>
    </SectionCard>
  );
}

function StatusLegend() {
  const statuses: Status[] = ["on_track", "off_track", "pending"];
  return (
    <ul className="flex items-center gap-3 text-xs text-muted-foreground" aria-label="Status legend">
      {statuses.map((s) => (
        <li key={s} className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={cn("grid size-4 place-items-center rounded border text-[10px]", STATUS_CELL_CLASSES[s])}
          >
            {STATUS_GLYPHS[s]}
          </span>
          {STATUS_LABELS[s]}
        </li>
      ))}
    </ul>
  );
}
