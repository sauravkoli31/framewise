import { describe, expect, test } from "vitest";
import type { ProgressStep, ProgressVideo } from "../api/models";
import {
  progressPercent,
  statusLabel,
  videoState,
  visibleSteps,
} from "../progress";

function vid(
  over: Partial<ProgressVideo> & { steps: ProgressStep[] },
): ProgressVideo {
  return {
    id: 1,
    filename: "a.mp4",
    valid: true,
    current_step: null,
    eta_seconds: 0,
    thumbnail_sha: null,
    container: "mp4",
    size: null,
    duration: null,
    width: null,
    height: null,
    ...over,
  };
}
const s = (
  name: ProgressStep["name"],
  state: ProgressStep["state"],
): ProgressStep => ({ name, state, duration_s: null });

test("CLUSTER is excluded from visible steps", () => {
  const v = vid({ steps: [s("PROBE", "done"), s("CLUSTER", "running")] });
  expect(visibleSteps(v).map((x) => x.name)).toEqual(["PROBE"]);
});

describe("videoState", () => {
  test("invalid wins when valid === false", () => {
    expect(videoState(vid({ valid: false, steps: [s("PROBE", "done")] }))).toBe(
      "invalid",
    );
  });
  test("failed when any visible step failed", () => {
    expect(
      videoState(
        vid({ steps: [s("PROBE", "done"), s("DETECT_FACES", "failed")] }),
      ),
    ).toBe("failed");
  });
  test("running from current_step", () => {
    expect(
      videoState(
        vid({
          current_step: "DETECT_FACES",
          steps: [s("PROBE", "done"), s("DETECT_FACES", "running")],
        }),
      ),
    ).toBe("running");
  });
  test("done when all visible steps done (CLUSTER ignored)", () => {
    expect(
      videoState(
        vid({
          steps: [
            s("PROBE", "done"),
            s("DETECT_FACES", "done"),
            s("CLUSTER", "running"),
          ],
        }),
      ),
    ).toBe("done");
  });
  test("pending otherwise", () => {
    expect(videoState(vid({ steps: [s("PROBE", "pending")] }))).toBe("pending");
  });
});

describe("statusLabel", () => {
  test("names the current running step", () => {
    expect(
      statusLabel(
        vid({
          current_step: "SAMPLE_FRAMES",
          steps: [s("SAMPLE_FRAMES", "running")],
        }),
      ),
    ).toBe("Sampling frames");
  });
  test("terminal labels", () => {
    expect(
      statusLabel(vid({ valid: false, steps: [s("PROBE", "done")] })),
    ).toBe("Invalid");
    expect(statusLabel(vid({ steps: [s("PROBE", "pending")] }))).toBe("Queued");
  });
});

describe("progressPercent", () => {
  test("fraction of done visible steps", () => {
    expect(
      progressPercent(
        vid({
          current_step: "DETECT_FACES",
          steps: [s("PROBE", "done"), s("DETECT_FACES", "running")],
        }),
      ),
    ).toBe(50);
  });
  test("done is 100, pending is 0", () => {
    expect(
      progressPercent(
        vid({ steps: [s("PROBE", "done"), s("DETECT_FACES", "done")] }),
      ),
    ).toBe(100);
    expect(progressPercent(vid({ steps: [s("PROBE", "pending")] }))).toBe(0);
  });
});
