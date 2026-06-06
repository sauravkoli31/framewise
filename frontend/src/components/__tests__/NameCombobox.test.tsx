import { render, screen, fireEvent } from "@testing-library/react";
import { NameCombobox } from "../NameCombobox";
import type { Person } from "../../lib/api/models";

const people: Person[] = [
  { id: 1, name: "Mom", cover_face_id: null, cover_crop_sha: null, face_count: 5 },
  { id: 2, name: "Maria", cover_face_id: null, cover_crop_sha: null, face_count: 3 },
];

test("filters existing people and selects one", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Ma" } });
  fireEvent.mouseDown(screen.getByText("Maria"));
  expect(onPick).toHaveBeenCalledWith({ person_id: 2 });
});

test("offers to create a new person for a novel name", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Dad" } });
  fireEvent.mouseDown(screen.getByText(/create .*dad/i));
  expect(onPick).toHaveBeenCalledWith({ name: "Dad" });
});

test("Enter creates the typed name when no exact match", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Zoe" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onPick).toHaveBeenCalledWith({ name: "Zoe" });
});
