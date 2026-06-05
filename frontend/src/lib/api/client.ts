export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await res.json();
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const body = await res.json();
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export const queryKeys = {
  jobsSummary: ["jobs", "summary"] as const,
};
