# Remote ML — Phase E: Frontend + Hardware Status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the operator toggle local↔remote ML from Settings — a new ML-Processing panel (mode, remote URI/token, test-connection, save) backed by `mlConfig` query hooks, plus `/system/hardware` reporting `mode`/`health` and the Hardware status reflecting it.

**Architecture:** Backend `/system/hardware` grows `mode` + `health`, proxying the remote `/v1/hardware` when remote+reachable. Frontend adds `mlConfig` client functions + React-Query hooks, MSW handlers, a self-contained `MlProcessingPanel` component (RTL-tested in isolation), and a `HardwareStatus` line showing the mode/health.

**Tech Stack:** FastAPI/httpx (backend), React + TypeScript + @tanstack/react-query + shadcn + sonner, MSW + vitest + Testing Library (frontend).

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "API surface" (`/system/hardware` proxy) + "Frontend (Settings)". Docker is Phase F.

---

## File Structure

- `backend/framewise/api/routers/system.py` (modify) — `/system/hardware` adds `mode` + `health`, proxies remote hardware when remote+reachable.
- `frontend/src/lib/api/client.ts` (modify) — `fetchMlConfig`, `updateMlConfig`, `testMlConfig`.
- `frontend/src/lib/api/models.ts` (modify) — `MlConfig` type.
- `frontend/src/hooks/queries/mlConfig.ts` (new) — `useMlConfig`, `useUpdateMlConfig`, `useTestMlConfig`.
- `frontend/src/components/MlProcessingPanel.tsx` (new) — the Settings panel (self-contained, RTL-testable).
- `frontend/src/app/Settings.tsx` (modify) — render `<MlProcessingPanel/>`.
- `frontend/src/components/HardwareStatus.tsx` (modify) — show `mode`/`health` line.
- `frontend/src/mocks/handlers.ts` (modify) — `/api/ml-config` GET/PUT/test handlers.
- Tests: `backend/tests/test_api_system_hardware_mode.py`, `frontend/src/hooks/queries/__tests__/mlConfig.test.tsx`, `frontend/src/components/__tests__/MlProcessingPanel.test.tsx` (new).

**Conventions:** backend tests `cd backend && pytest -q tests/<f>` (rc authoritative). frontend tests `cd frontend && npx vitest run <path>`; typecheck `cd frontend && npx tsc --noEmit`. MSW handlers return `{ok:true,data:...}`; client `apiGet/apiPost` unwrap `.data`. Commits plain.

---

## Task 1: `/system/hardware` reports `mode` + `health`

**Files:** Modify `backend/framewise/api/routers/system.py`; Test `backend/tests/test_api_system_hardware_mode.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_api_system_hardware_mode.py`:
```python
from fastapi.testclient import TestClient

from framewise.api.app import create_app


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_URI", raising=False)
    return TestClient(create_app(), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_hardware_local_mode(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    body = c.get("/api/system/hardware").json()["data"]
    assert body["mode"] == "local" and body["health"] == "healthy"
    assert "accelerator" in body and "metrics" in body


def test_hardware_remote_unreachable(monkeypatch, tmp_path):
    # Point at a dead remote -> mode remote, health unreachable (no crash).
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://127.0.0.1:9")  # closed port
    from framewise.db.models import AppConfig, Base
    from framewise.db.session import make_engine, make_session_factory
    from framewise.api.deps import get_engine
    get_engine.cache_clear()
    eng = make_engine(f"retired embedded database:///{tmp_path / 'data' / 'framewise.retired embedded database'}")  # default path
    # ensure schema + remote mode row
    import os
    os.makedirs(tmp_path / "data", exist_ok=True)
    Base.metadata.create_all(eng)
    with make_session_factory(eng)() as s:
        s.add(AppConfig(key="ml.mode", value="remote")); s.commit()
    c = _client(monkeypatch, tmp_path)
    body = c.get("/api/system/hardware").json()["data"]
    assert body["mode"] == "remote" and body["health"] == "unreachable"
```
(Note: the second test depends on the app using the data-dir DB at `<DATA_DIR>/framewise.retired embedded database`. If `get_engine`'s DB path differs, adapt the engine path to match `framewise.api.deps.get_engine` so the `AppConfig` row is visible to the request. The essential assertion is mode=remote → health=unreachable for a dead URL.)

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_api_system_hardware_mode.py`
Expected: FAIL (`KeyError: 'mode'`).

- [ ] **Step 3: Update the router**

Replace the body of `system_hardware` in `backend/framewise/api/routers/system.py`:
```python
@router.get("/system/hardware")
def system_hardware() -> dict:
    from framewise.db.session import make_session_factory
    from framewise.api.deps import get_engine
    from framewise.faces.backends import resolve_ml_config

    with make_session_factory(get_engine())() as s:
        cfg = resolve_ml_config(s)
    metrics = hardware_metrics()
    if cfg.mode == "remote":
        import httpx
        try:
            base = cfg.remote_uri.rstrip("/")
            with httpx.Client(timeout=3.0) as client:
                client.get(f"{base}/healthz").raise_for_status()
                hw = client.get(f"{base}/v1/hardware",
                                headers={"Authorization": f"Bearer {cfg.remote_token}"})
                hw.raise_for_status()
            return ok({"mode": "remote", "health": "healthy",
                       "accelerator": hw.json(), "metrics": metrics})
        except Exception:  # noqa: BLE001 — display-only; never 500 the panel
            return ok({"mode": "remote", "health": "unreachable",
                       "accelerator": None, "metrics": metrics})
    return ok({"mode": "local", "health": "healthy",
               "accelerator": provider_info(), "metrics": metrics})
```
(Keep the existing top-of-file imports: `ok`, `provider_info`, `hardware_metrics`, `router`.)

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_api_system_hardware_mode.py`
Expected: PASS (2). If the remote-unreachable test's DB wiring is fiddly, simplify it to assert only `mode/health` for the dead URL (drop the AppConfig row and instead set mode via env if a `FRAMEWISE_ML_MODE` shortcut exists — but prefer the AppConfig row to match production). The local test must pass regardless.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/routers/system.py backend/tests/test_api_system_hardware_mode.py
git commit -m "feat(api): /system/hardware reports ml mode + remote health (Phase E)"
```

---

## Task 2: ml-config client functions + type

**Files:** Modify `frontend/src/lib/api/client.ts`, `frontend/src/lib/api/models.ts`

- [ ] **Step 1: Add the type** in `frontend/src/lib/api/models.ts`:
```typescript
export interface MlConfig {
  mode: "local" | "remote";
  remote_uri: string;
  token_set: boolean;
  timeout_seconds: number;
  batch_size: number;
}

export interface MlConfigTestResult {
  ok: boolean;
  hardware: unknown | null;
  error: string | null;
}
```

- [ ] **Step 2: Add client functions** in `frontend/src/lib/api/client.ts` (use the existing `apiGet`/`apiPost`; import the types):
```typescript
import type { MlConfig, MlConfigTestResult } from "./models";

export function fetchMlConfig() {
  return apiGet<MlConfig>("/api/ml-config");
}

export function updateMlConfig(body: {
  mode: string; remote_uri: string; remote_token?: string | null;
  timeout_seconds: number; batch_size: number;
}) {
  return apiPost<MlConfig>("/api/ml-config", body);  // PUT below if apiPut exists
}

export function testMlConfig(body: {
  remote_uri: string; remote_token?: string | null; timeout_seconds?: number;
}) {
  return apiPost<MlConfigTestResult>("/api/ml-config/test", body);
}
```
Note: the backend route is `PUT /api/ml-config`. If `client.ts` has an `apiPut` helper, use it for `updateMlConfig`; if not, add one mirroring `apiPost` (same body, `method: "PUT"`), since the backend declares PUT. Verify which exists and wire accordingly (the GET/test use apiGet/apiPost as shown).

- [ ] **Step 3: (verified at Task 3 — no standalone test; covered by the hook tests via MSW)**

- [ ] **Step 4: Commit** (after Task 3 typechecks, to keep the commit compilable) — see Task 3.

---

## Task 3: `mlConfig` query hooks + tests

**Files:** Create `frontend/src/hooks/queries/mlConfig.ts`; Test `frontend/src/hooks/queries/__tests__/mlConfig.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/hooks/queries/__tests__/mlConfig.test.tsx`:
```typescript
import type { ReactNode } from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useMlConfig, useUpdateMlConfig, useTestMlConfig } from "../mlConfig";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

test("useMlConfig fetches the current config", async () => {
  const { result } = renderHook(() => useMlConfig(), { wrapper });
  await waitFor(() => expect(result.current.data?.mode).toBeDefined());
  expect(result.current.data?.token_set).toBe(false);
});

test("useUpdateMlConfig PUTs the body", async () => {
  let method = "", body: unknown = null;
  server.use(http.put("*/api/ml-config", async ({ request }) => {
    method = request.method; body = await request.json();
    return HttpResponse.json({ ok: true, data: {
      mode: "remote", remote_uri: "http://gpu:8001", token_set: true,
      timeout_seconds: 60, batch_size: 16 } });
  }));
  const { result } = renderHook(() => useUpdateMlConfig(), { wrapper });
  result.current.mutate({ mode: "remote", remote_uri: "http://gpu:8001",
    remote_token: "s", timeout_seconds: 60, batch_size: 16 });
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(method).toBe("PUT");
  expect((body as { mode: string }).mode).toBe("remote");
});

test("useTestMlConfig posts a preflight", async () => {
  server.use(http.post("*/api/ml-config/test", () =>
    HttpResponse.json({ ok: true, data: { ok: true, hardware: { active: "X" }, error: null } })));
  const { result } = renderHook(() => useTestMlConfig(), { wrapper });
  result.current.mutate({ remote_uri: "http://gpu:8001", remote_token: "s" });
  await waitFor(() => expect(result.current.data?.ok).toBe(true));
});
```

- [ ] **Step 2: Run → FAIL**

Run: `cd frontend && npx vitest run src/hooks/queries/__tests__/mlConfig.test.tsx`
Expected: FAIL (cannot resolve `../mlConfig`).

- [ ] **Step 3: Create `frontend/src/hooks/queries/mlConfig.ts`**

```typescript
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchMlConfig, testMlConfig, updateMlConfig } from "../../lib/api/client";

export const mlConfigKeys = { config: ["ml-config"] as const };

export function useMlConfig() {
  return useQuery({ queryKey: mlConfigKeys.config, queryFn: fetchMlConfig });
}

export function useUpdateMlConfig(opts?: { onSuccess?: () => void; onError?: (e: unknown) => void }) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: updateMlConfig,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: mlConfigKeys.config });
      void qc.invalidateQueries({ queryKey: ["system", "hardware"] });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}

export function useTestMlConfig() {
  return useMutation({ mutationFn: testMlConfig });
}
```

- [ ] **Step 4: Add MSW handlers** in `frontend/src/mocks/handlers.ts` (so `useMlConfig` resolves in tests + dev). Add to the handlers array:
```typescript
  http.get("/api/ml-config", () =>
    HttpResponse.json({ ok: true, data: {
      mode: "local", remote_uri: "", token_set: false,
      timeout_seconds: 60, batch_size: 16 } })),
  http.put("/api/ml-config", async ({ request }) => {
    const b = (await request.json()) as { mode: string; remote_uri: string };
    return HttpResponse.json({ ok: true, data: {
      mode: b.mode, remote_uri: b.remote_uri, token_set: true,
      timeout_seconds: 60, batch_size: 16 } });
  }),
  http.post("/api/ml-config/test", () =>
    HttpResponse.json({ ok: true, data: {
      ok: true, hardware: { active: "CUDAExecutionProvider" }, error: null } })),
```

- [ ] **Step 5: Run → PASS + typecheck**

Run: `cd frontend && npx vitest run src/hooks/queries/__tests__/mlConfig.test.tsx && npx tsc --noEmit`
Expected: PASS (3 tests) + clean typecheck.

- [ ] **Step 6: Commit** (client + types + hooks + mocks together — first compilable unit)

```bash
git add frontend/src/lib/api/client.ts frontend/src/lib/api/models.ts frontend/src/hooks/queries/mlConfig.ts frontend/src/hooks/queries/__tests__/mlConfig.test.tsx frontend/src/mocks/handlers.ts
git commit -m "feat(web): ml-config client + query hooks + MSW handlers (Phase E)"
```

---

## Task 4: `MlProcessingPanel` component + RTL test

**Files:** Create `frontend/src/components/MlProcessingPanel.tsx`; Test `frontend/src/components/__tests__/MlProcessingPanel.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/MlProcessingPanel.test.tsx`:
```typescript
import type { ReactNode } from "react";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { MlProcessingPanel } from "../MlProcessingPanel";

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><MlProcessingPanel /></QueryClientProvider>,
  );
}

test("shows the current mode and toggles to remote", async () => {
  renderPanel();
  await waitFor(() => expect(screen.getByText(/ML Processing/i)).toBeInTheDocument());
  // default local handler -> Local selected
  expect(screen.getByRole("button", { name: /Local/i })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Remote/i }));
  // remote inputs appear
  expect(screen.getByPlaceholderText(/http/i)).toBeInTheDocument();
});

test("test-connection surfaces the remote hardware label", async () => {
  server.use(http.post("*/api/ml-config/test", () =>
    HttpResponse.json({ ok: true, data: {
      ok: true, hardware: { active_label: "NVIDIA GPU (CUDA)" }, error: null } })));
  renderPanel();
  await waitFor(() => screen.getByRole("button", { name: /Remote/i }));
  fireEvent.click(screen.getByRole("button", { name: /Remote/i }));
  fireEvent.click(screen.getByRole("button", { name: /Test connection/i }));
  await waitFor(() => expect(screen.getByText(/NVIDIA GPU \(CUDA\)/)).toBeInTheDocument());
});
```

- [ ] **Step 2: Run → FAIL**

Run: `cd frontend && npx vitest run src/components/__tests__/MlProcessingPanel.test.tsx`
Expected: FAIL (cannot resolve `../MlProcessingPanel`).

- [ ] **Step 3: Create `frontend/src/components/MlProcessingPanel.tsx`**

```tsx
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useMlConfig, useUpdateMlConfig, useTestMlConfig } from "../hooks/queries/mlConfig";

export function MlProcessingPanel() {
  const { data } = useMlConfig();
  const update = useUpdateMlConfig({
    onSuccess: () => toast.success("ML settings saved"),
    onError: (e) => toast.error(`Save failed: ${(e as Error).message}`),
  });
  const test = useTestMlConfig();

  const [mode, setMode] = useState<"local" | "remote">("local");
  const [uri, setUri] = useState("");
  const [token, setToken] = useState("");

  // Hydrate from the loaded config once.
  useEffect(() => {
    if (data) { setMode(data.mode); setUri(data.remote_uri); }
  }, [data]);

  const save = () =>
    update.mutate({
      mode, remote_uri: uri,
      // empty token field = leave the stored token unchanged
      remote_token: token === "" ? null : token,
      timeout_seconds: data?.timeout_seconds ?? 60,
      batch_size: data?.batch_size ?? 16,
    });

  const hw = test.data?.ok
    ? (test.data.hardware as { active_label?: string } | null)?.active_label
    : null;

  return (
    <section className="bg-card border border-border rounded-[10px] p-5 space-y-4">
      <div>
        <p className="text-eyebrow mb-0.5">Processing</p>
        <h2 className="font-display text-lg font-bold tracking-tight">ML Processing</h2>
      </div>

      <div className="flex gap-2">
        <Button type="button" variant={mode === "local" ? "default" : "outline"}
                size="sm" onClick={() => setMode("local")}>Local</Button>
        <Button type="button" variant={mode === "remote" ? "default" : "outline"}
                size="sm" onClick={() => setMode("remote")}>Remote</Button>
      </div>

      {mode === "remote" && (
        <div className="space-y-2">
          <Input placeholder="http://gpu-box:8001" value={uri}
                 onChange={(e) => setUri(e.target.value)} />
          <Input type="password"
                 placeholder={data?.token_set ? "•••••• (set — leave blank to keep)" : "shared token"}
                 value={token} onChange={(e) => setToken(e.target.value)} />
          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm"
                    disabled={test.isPending}
                    onClick={() => test.mutate({ remote_uri: uri, remote_token: token === "" ? null : token })}>
              {test.isPending ? "Testing…" : "Test connection"}
            </Button>
            {hw && <span className="text-meta">Connected · {hw}</span>}
            {test.data && !test.data.ok && (
              <span className="text-meta text-destructive">{test.data.error}</span>
            )}
          </div>
        </div>
      )}

      <Button type="button" size="sm" disabled={update.isPending} onClick={save}>
        {update.isPending ? "Saving…" : "Save"}
      </Button>
    </section>
  );
}
```

- [ ] **Step 4: Run → PASS**

Run: `cd frontend && npx vitest run src/components/__tests__/MlProcessingPanel.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/MlProcessingPanel.tsx frontend/src/components/__tests__/MlProcessingPanel.test.tsx
git commit -m "feat(web): ML Processing settings panel (mode toggle, test, save) (Phase E)"
```

---

## Task 5: Wire panel into Settings + HardwareStatus mode/health line

**Files:** Modify `frontend/src/app/Settings.tsx`, `frontend/src/components/HardwareStatus.tsx`

- [ ] **Step 1: Render the panel in Settings**

In `frontend/src/app/Settings.tsx`, add the import:
```typescript
import { MlProcessingPanel } from "../components/MlProcessingPanel";
```
and render it among the panels (e.g., just before the Hardware panel / `<HardwareStatus/>`):
```tsx
      <MlProcessingPanel />
```

- [ ] **Step 2: Show mode/health in HardwareStatus**

In `frontend/src/components/HardwareStatus.tsx`, the `useHardware()` data now includes `mode` and `health`. Near the top of the rendered output (where the accelerator label shows), add a small status line. After obtaining `const { data } = useHardware();` (or the existing destructure), render when present:
```tsx
      {data?.mode && (
        <p className="text-meta">
          ML processing: {data.mode === "remote"
            ? `remote · ${data.health === "healthy" ? "healthy" : "unreachable"}`
            : "local"}
        </p>
      )}
```
Place it adjacent to the existing accelerator/label block (match the component's current structure — it reads `data` from `useHardware`). Add `mode?: "local" | "remote"` and `health?: string` to whatever `HardwareStatus` type the component imports from `models.ts` if it's strongly typed, so `tsc` stays clean.

- [ ] **Step 3: Typecheck + the full frontend suite**

Run: `cd frontend && npx tsc --noEmit && npx vitest run`
Expected: clean typecheck; all tests pass (the new mlConfig + panel tests plus the existing suite). If `HardwareStatus`'s model type rejects `mode`/`health`, extend that interface in `models.ts`.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/app/Settings.tsx frontend/src/components/HardwareStatus.tsx frontend/src/lib/api/models.ts
git commit -m "feat(web): render ML panel in Settings + show ml mode/health in HardwareStatus (Phase E)"
```

---

## Task 6: Full frontend + backend suites green

- [ ] **Step 1:** `cd frontend && npx vitest run` → all pass; `cd frontend && npx tsc --noEmit` → clean.
- [ ] **Step 2:** `cd backend && python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?` → `rc=0` (the `/system/hardware` change is the only backend touch).
- [ ] **Step 3:** Commit only if anything needed touching.
