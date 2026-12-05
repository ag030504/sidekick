/** Calls to the Sidekick backend. */

export async function fetchHealth(): Promise<boolean> {
  const response = await fetch("/api/health");
  if (!response.ok) return false;
  const body: { ok: boolean } = await response.json();
  return body.ok;
}
