import { expect, test } from "vitest";
import { fetchActivity } from "../client";

test("fetchActivity returns the snapshot", async () => {
  const snap = await fetchActivity();
  expect(snap.totals.running).toBe(1);
  expect(snap.running[0].filename).toBe("clip.mp4");
  expect(snap.logs[0].message).toMatch(/detected/);
});
