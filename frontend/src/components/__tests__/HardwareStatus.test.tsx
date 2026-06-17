import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { HardwareStatus } from "../HardwareStatus";

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <HardwareStatus />
    </QueryClientProvider>,
  );
}

test("shows the active accelerator with a GPU badge and providers", async () => {
  renderPanel();
  // default handler reports CoreML + using_gpu. The active_label appears both as
  // the "In use" line and as a provider label, so assert at least one match.
  expect(
    (await screen.findAllByText("Apple GPU / Neural Engine (CoreML)")).length,
  ).toBeGreaterThan(0);
  expect(screen.getByText("GPU")).toBeInTheDocument(); // using_gpu badge
  expect(screen.getByText("active")).toBeInTheDocument();
  // providers list renders the CPU row
  expect(screen.getAllByText("CPU").length).toBeGreaterThan(0);
});

test("renders present live metrics (CPU %, RAM, load, GPU)", async () => {
  renderPanel();
  expect(await screen.findByText("68%")).toBeInTheDocument(); // cpu_percent rounded
  expect(screen.getByText("12 cores")).toBeInTheDocument();
  expect(screen.getByText("RAM")).toBeInTheDocument();
  expect(screen.getByText("Load average")).toBeInTheDocument();
  expect(screen.getByText("GPU utilization")).toBeInTheDocument();
});

test("nvidia-shaped GPU shows used/total memory and temperature when available", async () => {
  server.use(
    http.get("/api/system/hardware", () =>
      HttpResponse.json({
        ok: true,
        data: {
          accelerator: {
            active: "CUDAExecutionProvider",
            active_label: "NVIDIA GPU (CUDA)",
            using_gpu: true,
            selected_providers: ["CUDAExecutionProvider"],
            available: [
              {
                provider: "CUDAExecutionProvider",
                label: "NVIDIA GPU (CUDA)",
                accelerator: true,
              },
              {
                provider: "CPUExecutionProvider",
                label: "CPU",
                accelerator: false,
              },
            ],
          },
          metrics: {
            system: { cpu_percent: 10, cpu_count: 16 },
            gpu: {
              vendor: "nvidia",
              utilization_percent: 42,
              memory_used_bytes: 2_000_000_000,
              memory_total_bytes: 8_000_000_000,
              temperature_c: 55,
            },
            temperature_available: true,
          },
        },
      }),
    ),
  );
  renderPanel();
  expect(
    (await screen.findAllByText("NVIDIA GPU (CUDA)")).length,
  ).toBeGreaterThan(0);
  expect(screen.getByText("GPU temperature")).toBeInTheDocument();
  expect(screen.getByText("55°C")).toBeInTheDocument();
});

test("gracefully handles empty system metrics and absent gpu", async () => {
  server.use(
    http.get("/api/system/hardware", () =>
      HttpResponse.json({
        ok: true,
        data: {
          accelerator: {
            active: "CPUExecutionProvider",
            active_label: "CPU",
            using_gpu: false,
            selected_providers: ["CPUExecutionProvider"],
            available: [
              {
                provider: "CPUExecutionProvider",
                label: "CPU",
                accelerator: false,
              },
            ],
          },
          metrics: { system: {}, temperature_available: false },
        },
      }),
    ),
  );
  renderPanel();
  expect(
    await screen.findByText("Live metrics unavailable."),
  ).toBeInTheDocument();
  expect(screen.queryByText("GPU utilization")).not.toBeInTheDocument();
});
