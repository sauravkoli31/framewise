import { act, render, screen } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { ThemeToggle } from "../ThemeToggle";

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

test("clicking the toggle flips data-theme", async () => {
  render(
    <ThemeProvider>
      <ThemeToggle />
    </ThemeProvider>,
  );
  const btn = screen.getByRole("button", {
    name: /toggle light or dark theme/i,
  });
  expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  await act(async () => {
    btn.click();
  });
  expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
});
