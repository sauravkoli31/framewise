import { expect, test } from "@playwright/test";

// Full-stack smoke: the FastAPI-served SPA loads, and the api+worker+db job
// round-trip works. (The old version drove this through a temporary "Enqueue"
// button on Home; Home is now the discovery feed, so the round-trip is exercised
// via the API directly. A UI-reflects-jobs e2e arrives with the live jobs drawer
// in Plan 5/6, and the golden media path e2e in Plan 6.)
test("smoke: SPA serves the app and the api+worker round-trip works", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await expect(page.getByTestId("home")).toBeVisible(); // SPA served + router mounted

  const before = await (await request.get("/api/jobs/summary")).json();
  const beforeDone = before.data.totals.done as number;

  const enq = await request.post("/api/jobs/noop", { data: { echo: "e2e" } });
  expect(enq.ok()).toBeTruthy();

  // worker picks up the noop and the done counter advances
  await expect
    .poll(
      async () => {
        const s = await (await request.get("/api/jobs/summary")).json();
        return s.data.totals.done as number;
      },
      { timeout: 15000 },
    )
    .toBeGreaterThan(beforeDone);
});
