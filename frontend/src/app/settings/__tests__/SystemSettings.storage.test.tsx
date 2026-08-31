import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../../mocks/server";
import { SystemSettings } from "../SystemSettings";

const snapshot = {
  storage: {
    total_bytes: 5_368_709_120,
    data_directory_bytes: 1_073_741_824,
    database_bytes: 4_294_967_296,
    categories: {
      thumbnails: 104_857_600,
      face_crops: 209_715_200,
      preview_frames: 314_572_800,
      detection_frames: 157_286_400,
      preview_cache: 125_829_120,
      hero_crops: 52_428_800,
      reference_images: 41_943_040,
      pending_uploads: 10_485_760,
      other: 56_623_104,
    },
  },
  library: {
    videos: {
      active: 120,
      ready: 111,
      processing: 7,
      failed: 2,
      deleted: 4,
      source_bytes: 536_870_912_000,
    },
    named_people: 38,
    faces: 12_400,
    unreviewed_groups: 17,
    sources: 3,
    reference_images: 22,
  },
  jobs: { queued: 5, running: 2, failed: 1 },
};

const readySnapshot = {
  status: "ready" as const,
  refreshed_at: "2026-09-01T12:00:00+00:00",
  snapshot,
};

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SystemSettings />
    </QueryClientProvider>,
  );
}

test("shows storage footprint, artifact breakdown, and operational counts", async () => {
  server.use(
    http.get("/api/system/storage", () =>
      HttpResponse.json({ ok: true, data: readySnapshot }),
    ),
  );

  renderPage();

  expect(
    await screen.findByRole("heading", { name: "Storage & library" }),
  ).toBeInTheDocument();
  expect(await screen.findByText("5 GB")).toBeInTheDocument();
  expect(screen.getByText("PostgreSQL")).toBeInTheDocument();
  expect(screen.getByText("Face crops")).toBeInTheDocument();
  expect(screen.getByText("Named people")).toBeInTheDocument();
  expect(screen.getByText("38")).toBeInTheDocument();
  expect(screen.getByText("12,400")).toBeInTheDocument();
  expect(screen.getByText("500 GB")).toBeInTheDocument();
  expect(screen.getByText("7 processing")).toBeInTheDocument();
  expect(screen.getByText("2 failed")).toBeInTheDocument();
});

test("refreshes the snapshot only when requested", async () => {
  let requests = 0;
  server.use(
    http.get("/api/system/storage", ({ request }) => {
      requests += 1;
      if (requests === 2) {
        expect(new URL(request.url).searchParams.get("refresh")).toBe("true");
      }
      return HttpResponse.json({
        ok: true,
        data: {
          ...readySnapshot,
          snapshot: {
            ...snapshot,
            library: {
              ...snapshot.library,
              named_people: requests === 1 ? 38 : 39,
            },
          },
        },
      });
    }),
  );
  renderPage();
  expect(await screen.findByText("38")).toBeInTheDocument();

  fireEvent.click(
    screen.getByRole("button", { name: "Refresh storage metrics" }),
  );

  expect(await screen.findByText("39")).toBeInTheDocument();
  expect(requests).toBe(2);
});

test("polls while the first snapshot is measured in the background", async () => {
  let requests = 0;
  server.use(
    http.get("/api/system/storage", () => {
      requests += 1;
      return HttpResponse.json({
        ok: true,
        data:
          requests === 1
            ? { status: "refreshing", refreshed_at: null, snapshot: null }
            : readySnapshot,
      });
    }),
  );

  renderPage();

  expect(await screen.findByText("Measuring storage…")).toBeInTheDocument();
  expect(
    await screen.findByText("5 GB", {}, { timeout: 2_000 }),
  ).toBeInTheDocument();
  expect(requests).toBe(2);
});

test("explains when the storage snapshot is unavailable", async () => {
  server.use(
    http.get("/api/system/storage", () =>
      HttpResponse.json(
        { ok: false, error: { code: "unavailable", message: "failed" } },
        { status: 500 },
      ),
    ),
  );
  renderPage();

  expect(
    await screen.findByText(
      "Storage metrics are unavailable. Check the API and try again.",
    ),
  ).toBeInTheDocument();
});
