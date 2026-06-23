import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { SettingsLayout } from "../SettingsLayout";

test("renders the page heading and a nav link per category", () => {
  render(
    <MemoryRouter initialEntries={["/settings/appearance"]}>
      <SettingsLayout />
    </MemoryRouter>,
  );
  expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
  for (const name of ["Appearance", "Sources", "Processing", "System"]) {
    expect(screen.getByRole("link", { name })).toBeInTheDocument();
  }
});
