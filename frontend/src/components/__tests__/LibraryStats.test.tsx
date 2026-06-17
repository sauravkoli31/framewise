import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { LibraryStats } from "../LibraryStats";

function renderWithClient(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("renders video and people counts with thousands separators, but not faces", async () => {
  server.use(
    http.get("*/api/library/stats", () =>
      HttpResponse.json({
        ok: true,
        data: { videos: 1248, faces: 1204, people: 37 },
      }),
    ),
  );
  renderWithClient(<LibraryStats />);
  expect(await screen.findByText("1,248")).toBeInTheDocument();
  expect(screen.getByText("Videos")).toBeInTheDocument();
  expect(screen.getByText("37")).toBeInTheDocument();
  expect(screen.getByText("People")).toBeInTheDocument();
  // "Faces found" was removed from the hero
  expect(screen.queryByText("Faces found")).not.toBeInTheDocument();
  expect(screen.queryByText("1,204")).not.toBeInTheDocument();
});
