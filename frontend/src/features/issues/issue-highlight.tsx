"use client";

/**
 * The outcome of the last "Make it an Issue" in this tab: the status message shown next to the
 * Scorecard and the Issue row that gets `data-highlighted="true"`. It lives above both sections
 * because the Scorecard and the Issues list are separate components (and, in a meeting, separate
 * agenda sections).
 */
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import type { Issue } from "@/lib/api/types";

export interface MakeIssueOutcome {
  issue: Issue;
  created: boolean;
}

interface IssueHighlightValue {
  outcome: MakeIssueOutcome | null;
  setOutcome: (outcome: MakeIssueOutcome | null) => void;
}

const IssueHighlightContext = createContext<IssueHighlightValue | null>(null);

export function IssueHighlightProvider({ children }: { children: ReactNode }) {
  const [outcome, setOutcome] = useState<MakeIssueOutcome | null>(null);
  const value = useMemo(() => ({ outcome, setOutcome }), [outcome]);
  return <IssueHighlightContext.Provider value={value}>{children}</IssueHighlightContext.Provider>;
}

export function useIssueHighlight(): IssueHighlightValue {
  const value = useContext(IssueHighlightContext);
  if (!value) throw new Error("useIssueHighlight must be used inside <IssueHighlightProvider>");
  return value;
}

/** The status sentence for an outcome (contracts.md section 5). */
export function outcomeMessage({ issue, created }: MakeIssueOutcome): string {
  return created ? `Issue created: ${issue.title}` : `Existing Issue: ${issue.title}`;
}
