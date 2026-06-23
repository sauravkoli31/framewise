import { render, screen } from "@testing-library/react";
import { Panel } from "../Panel";

test("renders the eyebrow label, title heading, and children", () => {
  render(
    <Panel label="System" title="Hardware">
      <p>child content</p>
    </Panel>,
  );
  expect(screen.getByText("System")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Hardware" })).toBeInTheDocument();
  expect(screen.getByText("child content")).toBeInTheDocument();
});
