/** Meeting page (placeholder; the live Level 10 meeting arrives with the meeting slice). */
export default async function MeetingPage({ params }: { params: Promise<{ teamId: string }> }) {
  const { teamId } = await params;
  return (
    <main className="mx-auto max-w-6xl px-4 py-8" data-team-id={teamId}>
      <h1 className="text-2xl font-semibold">Meeting</h1>
    </main>
  );
}
