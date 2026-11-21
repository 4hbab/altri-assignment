import type { ReactNode } from "react";

import { TeamLayout } from "@/features/team/team-layout";

export default async function Layout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ teamId: string }>;
}) {
  const { teamId } = await params;
  return <TeamLayout teamId={teamId}>{children}</TeamLayout>;
}
