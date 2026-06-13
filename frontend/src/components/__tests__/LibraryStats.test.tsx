import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { LibraryStats } from "../LibraryStats";

function renderWithClient(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("renders the three counts with thousands separators", async () => {
  server.use(http.get("*/api/library/stats", () =>
    HttpResponse.json({ ok: true, data: { videos: 248, faces: 1204, people: 37 } })));
  renderWithClient(<LibraryStats />);
  expect(await screen.findByText("1,204")).toBeInTheDocument();
  expect(screen.getByText("Faces found")).toBeInTheDocument();
  expect(screen.getByText("248")).toBeInTheDocument();
  expect(screen.getByText("People")).toBeInTheDocument();
});
