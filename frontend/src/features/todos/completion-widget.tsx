import type { Completion, PlainDate } from "@/lib/api/types";
import { formatPercent, weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * Last closed week's To-Do completion (TD-2), exactly as the server computed it
 * (testid `todo-completion`, `data-meets-target`). No To-Dos due is shown as such, never 0%.
 */
export function CompletionWidget({ completion, week }: { completion: Completion | null; week: PlainDate }) {
  const meets = completion?.meets_target;
  return (
    <div className="flex items-center gap-3">
      <div
        data-testid="todo-completion"
        data-meets-target={completion ? String(completion.meets_target) : undefined}
        className={cn(
          "flex items-baseline gap-2 rounded-lg border px-3 py-1.5",
          completion === null && "bg-muted/50 text-muted-foreground",
          meets === true && "border-emerald-200 bg-emerald-50 text-emerald-900",
          meets === false && "border-rose-200 bg-rose-50 text-rose-900",
        )}
      >
        <span className="text-lg font-semibold tabular-nums">{formatPercent(completion?.rate_percent ?? null)}</span>
        {completion && (
          <span className="text-xs">
            {completion.done} of {completion.due} done, {completion.meets_target ? "target met" : "below target"}
          </span>
        )}
      </div>
      <span className="text-xs text-muted-foreground">
        Week of {weekLabel(week)}
        {completion && <> (target 90%)</>}
      </span>
    </div>
  );
}
