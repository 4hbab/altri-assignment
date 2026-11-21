"use client";

import { useState } from "react";

import { StatusBadge } from "@/components/common/status";
import { Button } from "@/components/ui/button";
import type { Rock } from "@/lib/api/types";
import { weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

const BAR: Record<Rock["status"], string> = {
  on_track: "bg-emerald-500",
  off_track: "bg-rose-500",
  complete: "bg-sky-500",
};

/** One Rock (testid `rock-row-{id}`): status text with `data-status`, progress, and its Milestones on demand. */
export function RockRow({ rock }: { rock: Rock }) {
  const [open, setOpen] = useState(false);
  const listId = `milestones-${rock.id}`;
  return (
    <li data-testid={`rock-row-${rock.id}`} data-status={rock.status} className="px-3 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
          <p className="font-medium break-words">{rock.title}</p>
          <p className="text-xs text-muted-foreground">{rock.owner.name}</p>
        </div>
        <StatusBadge status={rock.status} />
        <div className="flex w-36 items-center gap-2">
          <div
            role="progressbar"
            aria-label={`${rock.title} progress`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={rock.progress_percent}
            className="h-2 flex-1 overflow-hidden rounded-full bg-muted"
          >
            <div className={cn("h-full rounded-full", BAR[rock.status])} style={{ width: `${rock.progress_percent}%` }} />
          </div>
          <span className="w-10 text-right text-sm font-medium tabular-nums">{rock.progress_percent}%</span>
        </div>
        {rock.milestones.length > 0 ? (
          <Button variant="ghost" size="sm" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((v) => !v)}>
            {open ? "Hide milestones" : "Show milestones"}
          </Button>
        ) : (
          <span className="w-[8.5rem] text-center text-xs text-muted-foreground">No milestones</span>
        )}
      </div>
      {open && (
        <ul id={listId} aria-label={`Milestones of ${rock.title}`} className="mt-3 divide-y rounded-md border bg-muted/30">
          {rock.milestones.map((ms) => (
            <li key={ms.id} data-testid={`milestone-${ms.id}`} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span
                aria-hidden="true"
                className={cn(
                  "grid size-4 shrink-0 place-items-center rounded-full border text-[10px]",
                  ms.done ? "border-emerald-500 bg-emerald-500 text-white" : "border-slate-300",
                )}
              >
                {ms.done ? "✓" : ""}
              </span>
              <span className={cn("flex-1", ms.done && "text-muted-foreground line-through")}>{ms.title}</span>
              <span className="text-xs text-muted-foreground">Due {weekLabel(ms.due_date)}</span>
              <span className={cn("w-16 text-right text-xs", ms.done ? "text-emerald-700" : "text-muted-foreground")}>
                {ms.done ? "Done" : "Not done"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
