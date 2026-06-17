import { expect, test } from "@playwright/test";

// Seeded golden path: a pre-processed library (one unreviewed cluster of 2
// faces, one ready/playable video) is staged by scripts/seed_golden.py, then we
// drive the UI end to end:
//   Review -> name the cluster "Astro" -> People -> filter Library by Astro ->
//   open golden.mp4 -> confirm the player points at the stream.
//
// Navigation is done through the in-app nav (NavLink) rather than hard
// `page.goto("/review")` etc.: the SPA is served by Starlette StaticFiles with
// no history fallback, so a hard reload of a deep client route would 404. We
// load the SPA root once and then exercise real client-side routing.
test("golden path: review -> name -> filter -> play", async ({ page }) => {
  await page.goto("/");

  // ── 1. Review: name the unreviewed cluster ──────────────────────────────────
  await page.getByRole("link", { name: "Review" }).click();
  await expect(page).toHaveURL(/\/review$/);
  // Review now lands on the hero portrait; click it to expand the face grid and combobox.
  await page.getByTestId("hero-card").click({ timeout: 15000 });
  await expect(page.getByTestId("face-grid")).toBeVisible({ timeout: 15000 });

  const combobox = page.getByRole("combobox", { name: "Name this person" });
  await combobox.fill("Astro");
  // NameCombobox renders a `+ Create new person "<query>"` option once there's
  // no exact match (label changed in the browse-review overhaul, 9d89376).
  await page.getByRole("option", { name: 'Create new person "Astro"' }).click();

  // The undo toast (data-sonner-toast) confirms the name mutation landed.
  await expect(
    page.locator("[data-sonner-toast]").getByText("Named."),
  ).toBeVisible({ timeout: 15000 });

  // ── 2. People: the new person shows up; click through to a filtered Library ──
  // The people query is cached (staleTime 5s) and the Review page already warmed
  // it while empty; naming doesn't invalidate it. Re-mount the People route
  // (toggle Library <-> People) until the now-stale query refetches and "Astro"
  // appears — deterministic without any app-code change.
  const person = page.getByRole("link", { name: "Astro" }).first();
  await expect(async () => {
    await page.getByRole("link", { name: "Library" }).click();
    await expect(page).toHaveURL(/\/library$/);
    await page.getByRole("link", { name: "People" }).click();
    await expect(page).toHaveURL(/\/people$/);
    await expect(person).toBeVisible({ timeout: 2000 });
  }).toPass({ timeout: 20000 });
  await person.click();

  await expect(page).toHaveURL(/\/library\?people=/);

  // ── 3. Library: the seeded video appears for that person; open it ───────────
  const card = page.getByRole("link", { name: /golden\.mp4/ });
  await expect(card).toBeVisible({ timeout: 15000 });
  await card.click();

  // ── 4. Detail: the player points at the video stream ───────────────────────
  await expect(page.getByTestId("player-video")).toHaveAttribute(
    "src",
    /\/api\/videos\/\d+\/stream/,
    { timeout: 15000 },
  );
});
