import { test, expect } from "@playwright/test";

test("walking skeleton: enqueue → worker processes → UI reflects done", async ({
  page,
}) => {
  await page.goto("/");

  // Confirm the home page loaded
  await expect(page.getByTestId("home")).toBeVisible();

  // Click the Enqueue button
  await page.getByRole("button", { name: "Enqueue" }).click();

  // Wait for the done counter to become non-zero (worker processes the job)
  await expect(page.getByTestId("done")).not.toHaveText("0", {
    timeout: 15000,
  });
});
