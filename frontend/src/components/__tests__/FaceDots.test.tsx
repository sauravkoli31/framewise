import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { FaceDots } from "../FaceDots";

const people = [
  { id: 1, name: "Ana", cover_sha: "a" },
  { id: 2, name: "Ravi", cover_sha: "b" },
  { id: 3, name: "Mara", cover_sha: "c" },
  { id: 4, name: "Tom", cover_sha: "d" },
];

test("renders up to max avatars and an overflow count", () => {
  render(<FaceDots people={people} max={3} />);
  expect(screen.getAllByRole("img")).toHaveLength(3);
  expect(screen.getByText("+1")).toBeInTheDocument();
  expect(screen.getByTitle("Ana")).toBeInTheDocument();
});

test("renders nothing when there are no people", () => {
  const { container } = render(<FaceDots people={[]} />);
  expect(container).toBeEmptyDOMElement();
});
