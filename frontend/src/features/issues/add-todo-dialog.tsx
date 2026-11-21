"use client";

import { useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { errorMessage } from "@/lib/api/client";
import type { Issue, UserRef } from "@/lib/api/types";

import { useAddTodo } from "./use-issues";
import { titleError } from "./validation";

/**
 * Add a To-Do from an Issue (IS-6). Owners are the team's owner candidates from the server
 * (INT-6: Admins and Team Members of the team, plus any Admin). Due date = today + 7 (server).
 */
export function AddTodoDialog({
  teamId,
  issue,
  candidates,
  defaultOwnerId,
  onClose,
}: {
  teamId: string;
  issue: Issue | null;
  candidates: UserRef[];
  defaultOwnerId: string;
  onClose: () => void;
}) {
  return (
    <Dialog open={issue !== null} onOpenChange={(open) => !open && onClose()}>
      {issue && (
        <AddTodoForm
          key={issue.id}
          teamId={teamId}
          issue={issue}
          candidates={candidates}
          defaultOwnerId={defaultOwnerId}
          onClose={onClose}
        />
      )}
    </Dialog>
  );
}

function AddTodoForm({
  teamId,
  issue,
  candidates,
  defaultOwnerId,
  onClose,
}: {
  teamId: string;
  issue: Issue;
  candidates: UserRef[];
  defaultOwnerId: string;
  onClose: () => void;
}) {
  const [title, setTitle] = useState("");
  const [ownerId, setOwnerId] = useState(
    candidates.some((c) => c.id === defaultOwnerId) ? defaultOwnerId : (candidates[0]?.id ?? ""),
  );
  const [fieldError, setFieldError] = useState<string | null>(null);
  const addTodo = useAddTodo(teamId);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = titleError(title);
    setFieldError(problem);
    if (problem) return;
    addTodo.mutate({ issueId: issue.id, title: title.trim(), ownerId }, { onSuccess: onClose });
  };

  return (
    <DialogContent>
      <form onSubmit={submit} noValidate className="flex flex-col gap-4">
        <DialogHeader>
          <DialogTitle>Add a To-Do</DialogTitle>
          <DialogDescription>From: {issue.title}. Due in 7 days.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="todo-title" className="text-sm font-medium">
            To-Do title
          </label>
          <Input
            id="todo-title"
            value={title}
            aria-invalid={fieldError ? true : undefined}
            aria-describedby={fieldError ? "todo-title-error" : undefined}
            onChange={(e) => {
              setTitle(e.target.value);
              if (fieldError) setFieldError(null);
            }}
          />
          {fieldError && (
            <p id="todo-title-error" role="alert" className="text-sm text-destructive">
              {fieldError}
            </p>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="todo-owner" className="text-sm font-medium">
            Owner
          </label>
          <NativeSelect id="todo-owner" value={ownerId} onChange={(e) => setOwnerId(e.target.value)}>
            {candidates.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </NativeSelect>
        </div>
        {addTodo.isError && <ErrorAlert message={errorMessage(addTodo.error)} />}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={addTodo.isPending || ownerId === ""}>
            Create To-Do
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
