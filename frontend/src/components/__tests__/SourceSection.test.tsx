import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressSource, ProgressVideo } from "../../lib/api/models";
import { SourceSection } from "../SourceSection";

const v = (id: number): ProgressVideo => ({
  id,
  filename: `v${id}.mp4`,
  valid: true,
  current_step: null,
  eta_seconds: 0,
  thumbnail_sha: null,
  container: "mp4",
  size: null,
  duration: null,
  width: null,
  height: null,
  steps: [{ name: "PROBE", state: "pending", duration_s: null }],
});

const source: ProgressSource = {
  id: 7,
  label: "Movies / Family",
  counts: {
    discovered: 10,
    valid: 9,
    invalid: 1,
    pending: 8,
    detected: 3,
    done: 2,
  },
  percent_done: 20,
  eta_seconds: 60,
  invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
  videos: [],
};

test("list view renders rows and full-source counts + invalid files", () => {
  render(<SourceSection source={source} videos={[v(1), v(2)]} view="list" />);
  expect(screen.getByText("Movies / Family")).toBeInTheDocument();
  expect(screen.getByText("3/10 detected")).toBeInTheDocument();
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  expect(screen.getAllByTestId("progress-row")).toHaveLength(2);
  expect(screen.queryByTestId("progress-poster")).toBeNull();
});

test("invalid files render in a bounded scrollable panel with a count", () => {
  const many: ProgressSource = {
    ...source,
    invalid_files: Array.from({ length: 40 }, (_, i) => ({
      filename: `bad${i}.mkv`,
      reason: "no video stream",
    })),
  };
  render(<SourceSection source={many} videos={[v(1)]} view="list" />);
  expect(screen.getByText(/40 invalid files/)).toBeInTheDocument();
  const list = screen.getByTestId("invalid-files");
  expect(list.className).toContain("overflow-y-auto");
  expect(list.className).toContain("max-h-36");
  expect(list.children).toHaveLength(40);
});

test("shows 'done' once detection is complete and everything is clustered", () => {
  const finished: ProgressSource = {
    ...source,
    counts: {
      discovered: 10,
      valid: 9,
      invalid: 1,
      pending: 0,
      detected: 9,
      done: 9,
    },
  };
  render(<SourceSection source={finished} videos={[v(1)]} view="list" />);
  expect(screen.getByText("9/10 done")).toBeInTheDocument();
});

test("grid view renders posters", () => {
  render(
    <SourceSection source={source} videos={[v(1), v(2), v(3)]} view="grid" />,
  );
  expect(screen.getAllByTestId("progress-poster")).toHaveLength(3);
  expect(screen.queryByTestId("progress-row")).toBeNull();
});
