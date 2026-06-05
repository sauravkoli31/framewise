async function parseJson(res: Response) {
  const ct = res.headers.get("content-type") ?? "";
  if (!res.ok && !ct.includes("application/json")) {
    throw new Error(`request failed: ${res.status}`);
  }
  return res.json();
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await parseJson(res);
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const body = await parseJson(res);
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export const queryKeys = {
  jobsSummary: ["jobs", "summary"] as const,
};
