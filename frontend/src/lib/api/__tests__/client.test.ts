import { apiGet } from "../client";

test("apiGet unwraps the ok envelope", async () => {
  const data = await apiGet<{ totals: Record<string, number> }>("/jobs/summary");
  expect(data.totals.queued).toBe(0);
});
