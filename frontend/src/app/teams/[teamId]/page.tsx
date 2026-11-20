/** Team page (placeholder; Scorecard, Issues, To-Dos and Rocks arrive with the main pages slice). */
export default async function TeamPage({ params }: { params: Promise<{ teamId: string }> }) {
  const { teamId } = await params;
  return (
    <main className="mx-auto max-w-6xl px-4 py-8" data-team-id={teamId}>
      <h1 className="text-2xl font-semibold">Team</h1>
    </main>
  );
}
