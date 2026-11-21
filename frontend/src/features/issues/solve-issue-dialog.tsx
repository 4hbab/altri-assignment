"use client";

import { useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { errorMessage } from "@/lib/api/client";
import type { Issue } from "@/lib/api/types";

import { useSolveIssue } from "./use-issues";
import { noteError } from "./validation";

/**
 * Solve an Issue with a resolution note (IS-5). The parent keeps the target Issue, so the dialog
 * (and the typed note) survives a real-time refresh that removes the row; submitting then shows
 * the server's 409 inside the dialog (E2E-14b). Errors render inside the dialog content because
 * the rest of the page is aria-hidden while the modal is open.
 */
export function SolveIssueDialog({ teamId, issue, onClose }: { teamId: string; issue: Issue | null; onClose: () => void }) {
  return (
    <Dialog open={issue !== null} onOpenChange={(open) => !open && onClose()}>
      {issue && <SolveIssueForm key={issue.id} teamId={teamId} issue={issue} onClose={onClose} />}
    </Dialog>
  );
}

function SolveIssueForm({ teamId, issue, onClose }: { teamId: string; issue: Issue; onClose: () => void }) {
  const [note, setNote] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const solve = useSolveIssue(teamId);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = noteError(note);
    setFieldError(problem);
    if (problem) return;
    solve.mutate({ issueId: issue.id, note: note.trim() }, { onSuccess: onClose });
  };

  return (
    <DialogContent>
      <form onSubmit={submit} noValidate className="flex flex-col gap-4">
        <DialogHeader>
          <DialogTitle>Solve an Issue</DialogTitle>
          <DialogDescription>{issue.title}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="resolution-note" className="text-sm font-medium">
            Resolution note
          </label>
          <textarea
            id="resolution-note"
            value={note}
            rows={4}
            placeholder="What did the team decide?"
            aria-invalid={fieldError ? true : undefined}
            aria-describedby={fieldError ? "resolution-note-error" : undefined}
            onChange={(e) => {
              setNote(e.target.value);
              if (fieldError) setFieldError(null);
            }}
            className="w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive"
          />
          {fieldError && (
            <p id="resolution-note-error" role="alert" className="text-sm text-destructive">
              {fieldError}
            </p>
          )}
        </div>
        {solve.isError && <ErrorAlert message={errorMessage(solve.error)} />}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={solve.isPending}>
            Solve issue
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
