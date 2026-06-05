import { render, screen } from "@testing-library/react";
import { StatusChip } from "../StatusChip";

test("maps card status to label", () => {
  render(<StatusChip status="detecting_faces" />);
  expect(screen.getByText(/detecting faces/i)).toBeInTheDocument();
});
