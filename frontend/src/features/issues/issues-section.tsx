"use client";

import { useState, type ComponentProps } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { Button } from "@/components/ui/button";
import { useTeamContext } from "@/features/team/team-context";
import { errorMessage } from "@/lib/api/client";
import type { Issue } from "@/lib/api/types";

import { AddTodoDialog } from "./add-todo-dialog";
import { CreateIssueForm } from "./create-issue-form";
import { useIssueHighlight } from "./issue-highlight";
import { IssueRow } from "./issue-row";
import { SolveIssueDialog } from "./solve-issue-dialog";
import { useIssues, useSetPriority } from "./use-issues";

/**
 * The Issues section (IS-1..6), used on the team page and in the meeting's IDS step (MT-10).
 * Dialog targets live here, above the lists, so an open dialog survives the row disappearing.
 */
export function IssuesSection() {
  const { teamId, team, me, canWrite } = useTeamContext();
  const unsolved = useIssues(teamId, "unsolved");
  const setPriority = useSetPriority(teamId);
  const { outcome } = useIssueHighlight();
  const [showSolved, setShowSolved] = useState(false);
  const [solveTarget, setSolveTarget] = useState<Issue | null>(null);
  const [todoTarget, setTodoTarget] = useState<Issue | null>(null);

  const rowProps = (issue: Issue) => ({
    issue,
    canWrite,
    highlighted: outcome?.issue.id === issue.id,
    onPriority: (priority: number | null, expected: number | null) =>
      setPriority.mutateAsync({ issueId: issue.id, priority, expected }).catch(() => undefined),
    onSolve: () => setSolveTarget(issue),
    onAddTodo: () => setTodoTarget(issue),
  });

  return (
    <SectionCard
      title="Issues"
      description={
        unsolved.data
          ? `${unsolved.data.length} open, highest priority first`
          : undefined
      }
    >
      <div className="flex flex-col gap-3">
        {canWrite && <CreateIssueForm teamId={teamId} />}
        {setPriority.isError && (
          <ErrorAlert message={errorMessage(setPriority.error)} onDismiss={() => setPriority.reset()} />
        )}
        {unsolved.isPending && <p className="text-sm text-muted-foreground">Loading Issues…</p>}
        {unsolved.isError && <ErrorAlert message={errorMessage(unsolved.error)} />}
        {unsolved.data && (
          <ul data-testid="issues-list" aria-label="Open Issues" className="divide-y rounded-lg border">
            {unsolved.data.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-muted-foreground">No open Issues.</li>
            )}
            {unsolved.data.map((issue) => (
              <IssueRow key={issue.id} {...rowProps(issue)} />
            ))}
          </ul>
        )}

        <div>
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={showSolved}
            aria-controls={showSolved ? "solved-issues" : undefined}
            onClick={() => setShowSolved((v) => !v)}
          >
            <span aria-hidden="true">{showSolved ? "▾" : "▸"}</span>
            Solved issues
          </Button>
          {showSolved && <SolvedIssues id="solved-issues" teamId={teamId} rowProps={rowProps} />}
        </div>
      </div>

      <SolveIssueDialog teamId={teamId} issue={solveTarget} onClose={() => setSolveTarget(null)} />
      <AddTodoDialog
        teamId={teamId}
        issue={todoTarget}
        candidates={team.owner_candidates}
        defaultOwnerId={me.id}
        onClose={() => setTodoTarget(null)}
      />
    </SectionCard>
  );
}

function SolvedIssues({
  id,
  teamId,
  rowProps,
}: {
  id: string;
  teamId: string;
  rowProps: (issue: Issue) => ComponentProps<typeof IssueRow>;
}) {
  const solved = useIssues(teamId, "solved");
  return (
    <div id={id} className="mt-2">
      {solved.isPending && <p className="text-sm text-muted-foreground">Loading solved Issues…</p>}
      {solved.isError && <ErrorAlert message={errorMessage(solved.error)} />}
      {solved.data && (
        <ul data-testid="solved-issues-list" aria-label="Solved Issues" className="divide-y rounded-lg border bg-muted/20">
          {solved.data.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground">No solved Issues yet.</li>
          )}
          {solved.data.map((issue) => (
            <IssueRow key={issue.id} {...rowProps(issue)} />
          ))}
        </ul>
      )}
    </div>
  );
}
