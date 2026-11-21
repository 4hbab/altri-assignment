"use client";

import { useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { errorMessage } from "@/lib/api/client";

import { PrioritySelect } from "./priority-select";
import { useCreateIssue } from "./use-issues";
import { titleError } from "./validation";

/** Create an Issue (IS-3). The owner is always the creator (set by the server). */
export function CreateIssueForm({ teamId }: { teamId: string }) {
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState<number | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const create = useCreateIssue(teamId);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = titleError(title);
    setFieldError(problem);
    if (problem) return;
    create.mutate(
      { title: title.trim(), priority },
      {
        onSuccess: () => {
          setTitle("");
          setPriority(null);
        },
      },
    );
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-2 rounded-lg border border-dashed bg-muted/30 p-3">
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-48 flex-1 flex-col gap-1">
          <label htmlFor="new-issue-title" className="text-xs font-medium text-muted-foreground">
            Issue title
          </label>
          <Input
            id="new-issue-title"
            value={title}
            placeholder="What's getting in the way?"
            aria-invalid={fieldError ? true : undefined}
            aria-describedby={fieldError ? "new-issue-title-error" : undefined}
            onChange={(e) => {
              setTitle(e.target.value);
              if (fieldError) setFieldError(null);
            }}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="new-issue-priority" className="text-xs font-medium text-muted-foreground">
            Priority
          </label>
          <PrioritySelect id="new-issue-priority" value={priority} onChange={setPriority} className="w-28" />
        </div>
        <Button type="submit" disabled={create.isPending}>
          Add issue
        </Button>
      </div>
      {fieldError && (
        <p id="new-issue-title-error" role="alert" className="text-sm text-destructive">
          {fieldError}
        </p>
      )}
      {create.isError && <ErrorAlert message={errorMessage(create.error)} onDismiss={() => create.reset()} />}
    </form>
  );
}
