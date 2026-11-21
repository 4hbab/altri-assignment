import type { MeetingState } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/** The agenda (MT-1) from the server, with the current section marked aria-current="step". */
export function Agenda({ meeting }: { meeting: MeetingState }) {
  const currentIndex = meeting.agenda.findIndex((a) => a.section === meeting.section);
  return (
    <ol aria-label="Agenda" className="grid grid-cols-3 gap-2">
      {meeting.agenda.map((item, index) => {
        const current = index === currentIndex;
        const done = index < currentIndex || meeting.status === "ended";
        return (
          <li
            key={item.section}
            data-testid={`agenda-item-${item.section}`}
            aria-current={current && meeting.status === "active" ? "step" : undefined}
            className={cn(
              "flex flex-col gap-0.5 rounded-lg border px-3 py-2 transition-colors",
              current && meeting.status === "active" && "border-primary bg-primary text-primary-foreground shadow-sm",
              done && !current && "bg-muted/60 text-muted-foreground",
            )}
          >
            <span className="flex items-center justify-between gap-2 text-sm font-semibold">
              <span>
                <span aria-hidden="true" className="mr-1.5 tabular-nums opacity-60">
                  {index + 1}
                </span>
                {item.title}
              </span>
              {current && meeting.status === "active" && (
                <span className="rounded-full bg-primary-foreground/20 px-1.5 text-[10px] tracking-wide uppercase">Now</span>
              )}
              {done && !current && (
                <span>
                  <span aria-hidden="true">✓</span>
                  <span className="sr-only">(done)</span>
                </span>
              )}
            </span>
            <span className={cn("text-xs", current ? "opacity-80" : "text-muted-foreground")}>{item.minutes} min</span>
          </li>
        );
      })}
    </ol>
  );
}
