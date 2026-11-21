"use client";

import { SectionCard } from "@/components/common/section-card";
import { NativeSelect } from "@/components/ui/native-select";
import type { MeetingState, UserSummary } from "@/lib/api/types";
import { ratingLabel, weekLabel } from "@/lib/format";

/**
 * Conclude (MT-8, MT-10): the To-Dos created and Issues solved during this meeting, as the server
 * reports them (live, via `meeting` pushes), and the 1–10 ratings with the server's average.
 */
export function ConcludePanel({
  meeting,
  canRate,
  myRating,
  ratingPending,
  onRate,
}: {
  meeting: MeetingState;
  canRate: boolean;
  /** The rating to show as selected: the in-flight choice, else the server's. */
  myRating: number | null;
  ratingPending: boolean;
  onRate: (rating: number) => void;
}) {
  const names = new Map<string, UserSummary>(meeting.attendees.map((a) => [a.id, a]));
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
      <div className="flex flex-col gap-6">
        <SectionCard title="New To-Dos" description="Created during this meeting. Each is due in seven days.">
          {meeting.todos_created.length === 0 ? (
            <p className="text-sm text-muted-foreground">No To-Dos were created in this meeting.</p>
          ) : (
            <ul aria-label="New To-Dos" className="divide-y rounded-lg border">
              {meeting.todos_created.map((todo) => (
                <li key={todo.id} className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2.5">
                  <span className="text-sm font-medium">{todo.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {todo.owner.name}, due {weekLabel(todo.due_date)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
        <SectionCard title="Issues solved" description="Solved during this meeting.">
          {meeting.issues_solved.length === 0 ? (
            <p className="text-sm text-muted-foreground">No Issues were solved in this meeting.</p>
          ) : (
            <ul aria-label="Issues solved" className="divide-y rounded-lg border">
              {meeting.issues_solved.map((issue) => (
                <li key={issue.id} className="px-3 py-2.5">
                  <p className="text-sm font-medium">{issue.title}</p>
                  {issue.resolution_note && <p className="text-xs text-muted-foreground">{issue.resolution_note}</p>}
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
      </div>

      <SectionCard title="Rate the meeting" description="1 to 10. You can change it until the meeting ends.">
        <div className="flex flex-col gap-4">
          <div data-testid="meeting-rating" className="flex items-baseline gap-2">
            <span className="text-4xl font-bold tabular-nums">{ratingLabel(meeting.average_rating)}</span>
            {meeting.average_rating !== null && (
              <span className="text-sm text-muted-foreground">
                average of {meeting.ratings.length} {meeting.ratings.length === 1 ? "rating" : "ratings"}
              </span>
            )}
          </div>
          {canRate && (
            <div className="flex items-center gap-2">
              <label htmlFor="rating-input" className="text-sm font-medium">
                Your rating
              </label>
              <NativeSelect
                id="rating-input"
                data-testid="rating-input"
                value={myRating === null ? "" : String(myRating)}
                aria-busy={ratingPending || undefined}
                onChange={(e) => e.target.value !== "" && onRate(Number(e.target.value))}
                className="w-24"
              >
                <option value="" disabled>
                  Choose
                </option>
                {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={String(n)}>
                    {n}
                  </option>
                ))}
              </NativeSelect>
            </div>
          )}
          {meeting.ratings.length > 0 && (
            <ul aria-label="Ratings" className="flex flex-col gap-1 text-sm">
              {meeting.ratings.map((r) => (
                <li key={r.user_id} className="flex justify-between">
                  <span className="text-muted-foreground">{names.get(r.user_id)?.name ?? r.user_id}</span>
                  <span className="font-medium tabular-nums">{r.rating}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </SectionCard>
    </div>
  );
}
