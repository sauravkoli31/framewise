import { act, render, screen } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";
import { ThemeProvider, useTheme } from "../ThemeProvider";

function Probe() {
  const { theme, toggle } = useTheme();
  return (
    <button type="button" onClick={toggle}>
      theme:{theme}
    </button>
  );
}

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

test("defaults to system preference (light) when nothing is saved", () => {
  // tests/setup.ts mocks matchMedia -> matches:false (light)
  render(
    <ThemeProvider>
      <Probe />
    </ThemeProvider>,
  );
  expect(screen.getByRole("button")).toHaveTextContent("theme:light");
  expect(document.documentElement.getAttribute("data-theme")).toBe("light");
});

test("toggle flips theme, sets data-theme, and persists", async () => {
  render(
    <ThemeProvider>
      <Probe />
    </ThemeProvider>,
  );
  await act(async () => {
    screen.getByRole("button").click();
  });
  expect(screen.getByRole("button")).toHaveTextContent("theme:dark");
  expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  expect(localStorage.getItem("fw-theme")).toBe("dark");
});

test("reads a saved theme from localStorage", () => {
  localStorage.setItem("fw-theme", "dark");
  render(
    <ThemeProvider>
      <Probe />
    </ThemeProvider>,
  );
  expect(screen.getByRole("button")).toHaveTextContent("theme:dark");
  expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
});
