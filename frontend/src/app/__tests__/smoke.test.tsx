import { render, screen } from "@testing-library/react";
import { AppRouter } from "../router";

test("renders home", () => {
  render(<AppRouter />);
  expect(screen.getByTestId("home")).toBeInTheDocument();
});
