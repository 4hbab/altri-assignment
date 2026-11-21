import type { MeetingState } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/** Attendee chips (`attendee-{userId}`), in the server's order; the facilitator is marked. */
export function Attendees({ meeting, meId }: { meeting: MeetingState; meId: string }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs font-medium text-muted-foreground">Attendees</span>
      <ul aria-label="Attendees" className="flex flex-wrap gap-2">
        {meeting.attendees.map((a) => {
          const facilitator = a.id === meeting.facilitator.id;
          return (
            <li
              key={a.id}
              data-testid={`attendee-${a.id}`}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border bg-background px-2.5 py-1 text-sm",
                facilitator && "border-primary/40",
              )}
            >
              <span aria-hidden="true" className="grid size-5 place-items-center rounded-full bg-muted text-[10px] font-semibold">
                {initials(a.name)}
              </span>
              <span>
                {a.name}
                {a.id === meId && <span className="text-muted-foreground"> (you)</span>}
              </span>
              {facilitator && (
                <span className="rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-semibold text-primary-foreground uppercase">
                  Facilitator
                </span>
              )}
              {a.role === "observer" && <span className="text-xs text-muted-foreground">Observer</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}
