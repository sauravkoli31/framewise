import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useMlConfig, useTestMlConfig, useUpdateMlConfig } from "../mlConfig";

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
  let method = "",
    body: unknown = null;
  server.use(
    http.put("*/api/ml-config", async ({ request }) => {
      method = request.method;
      body = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          mode: "remote",
          remote_uri: "http://gpu:8001",
          token_set: true,
          timeout_seconds: 60,
          batch_size: 16,
        },
      });
    }),
  );
  const { result } = renderHook(() => useUpdateMlConfig(), { wrapper });
  result.current.mutate({
    mode: "remote",
    remote_uri: "http://gpu:8001",
    remote_token: "s",
    timeout_seconds: 60,
    batch_size: 16,
  });
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(method).toBe("PUT");
  expect((body as { mode: string }).mode).toBe("remote");
});

test("useTestMlConfig posts a preflight", async () => {
  server.use(
    http.post("*/api/ml-config/test", () =>
      HttpResponse.json({
        ok: true,
        data: { ok: true, hardware: { active: "X" }, error: null },
      }),
    ),
  );
  const { result } = renderHook(() => useTestMlConfig(), { wrapper });
  result.current.mutate({ remote_uri: "http://gpu:8001", remote_token: "s" });
  await waitFor(() => expect(result.current.data?.ok).toBe(true));
});
