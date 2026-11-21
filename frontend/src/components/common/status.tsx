import type { RockStatus, Status } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/**
 * One visual language for server-computed statuses. Colour is never the only signal: each
 * status also has a text label and a glyph, and elements carry `data-status`.
 */
type AnyStatus = Status | RockStatus;

export const STATUS_LABELS: Record<AnyStatus, string> = {
  on_track: "On track",
  off_track: "Off track",
  pending: "Pending",
  complete: "Complete",
};

export const STATUS_GLYPHS: Record<AnyStatus, string> = {
  on_track: "✓",
  off_track: "✕",
  pending: "…",
  complete: "★",
};

export const STATUS_BADGE_CLASSES: Record<AnyStatus, string> = {
  on_track: "border-emerald-200 bg-emerald-50 text-emerald-800",
  off_track: "border-rose-200 bg-rose-50 text-rose-800",
  pending: "border-slate-200 bg-slate-50 text-slate-600",
  complete: "border-sky-200 bg-sky-50 text-sky-800",
};

export const STATUS_CELL_CLASSES: Record<Status, string> = {
  on_track: "bg-emerald-50 text-emerald-900",
  off_track: "bg-rose-50 text-rose-900",
  pending: "bg-transparent text-muted-foreground",
};

export function StatusBadge({ status, className }: { status: AnyStatus; className?: string }) {
  return (
    <span
      data-status={status}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        STATUS_BADGE_CLASSES[status],
        className,
      )}
    >
      <span aria-hidden="true">{STATUS_GLYPHS[status]}</span>
      <span>{STATUS_LABELS[status]}</span>
    </span>
  );
}
