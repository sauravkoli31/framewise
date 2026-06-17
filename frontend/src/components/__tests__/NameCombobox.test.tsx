import { fireEvent, render, screen } from "@testing-library/react";
import type { Person } from "../../lib/api/models";
import { NameCombobox } from "../NameCombobox";

const people: Person[] = [
  {
    id: 1,
    name: "Mom",
    cover_face_id: null,
    cover_crop_sha: "aa",
    face_count: 5,
    video_count: 2,
  },
  {
    id: 2,
    name: "Maria",
    cover_face_id: null,
    cover_crop_sha: null,
    face_count: 3,
    video_count: 1,
  },
];

function setup(selectedCount = 4) {
  const onPick = vi.fn();
  render(
    <NameCombobox
      people={people}
      selectedCount={selectedCount}
      onPick={onPick}
    />,
  );
  return { onPick, input: screen.getByRole("combobox") };
}

test("dropdown stays closed until the user types (not merely on focus)", () => {
  const { input } = setup();
  expect(screen.queryByRole("listbox")).toBeNull(); // closed on mount
  fireEvent.focus(input);
  expect(screen.queryByRole("listbox")).toBeNull(); // focus alone does NOT open it
  fireEvent.change(input, { target: { value: "Ma" } });
  expect(screen.getByRole("listbox")).toBeInTheDocument(); // typing opens it
  fireEvent.change(input, { target: { value: "" } });
  expect(screen.queryByRole("listbox")).toBeNull(); // clearing closes it again
});

test("filters existing people (fuzzy) and selects one via mousedown", () => {
  const { onPick } = setup();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Ma" } });
  fireEvent.mouseDown(screen.getByText("Maria"));
  expect(onPick).toHaveBeenCalledWith({ person_id: 2 });
});

test("offers a Create-new row for a novel name", () => {
  const { onPick } = setup();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Dad" } });
  fireEvent.mouseDown(screen.getByText(/create new person "dad"/i));
  expect(onPick).toHaveBeenCalledWith({ name: "Dad" });
});

test("dropdown options show name + video count", () => {
  setup();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  const opt = screen.getByRole("option", { name: /mom/i });
  expect(opt).toHaveTextContent("Mom");
  expect(opt).toHaveTextContent("2 videos");
});

test("primary button morphs to 'Merge into {Name}' when query matches a person", () => {
  setup();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  expect(
    screen.getByRole("button", { name: /merge into mom/i }),
  ).toBeInTheDocument();
});

test("primary button reads 'Name {n} selected' for a novel name", () => {
  setup(7);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Zoe" } });
  expect(
    screen.getByRole("button", { name: /name 7 selected/i }),
  ).toBeInTheDocument();
});

test("ArrowDown highlights an option (aria-activedescendant) and Enter commits it", () => {
  const { onPick, input } = setup();
  fireEvent.change(input, { target: { value: "Mari" } }); // unambiguously -> Maria
  fireEvent.keyDown(input, { key: "ArrowDown" }); // highlight first option (Maria)
  expect(input.getAttribute("aria-activedescendant")).toBeTruthy();
  const active = screen.getByRole("option", { selected: true });
  expect(active).toHaveTextContent("Maria");
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onPick).toHaveBeenCalledWith({ person_id: 2 });
});

test("Enter on the primary commits the typed name when nothing is highlighted", () => {
  const { onPick, input } = setup();
  fireEvent.change(input, { target: { value: "Zoe" } });
  // ArrowDown twice: Zoe has no person match, so option 0 is the Create row.
  fireEvent.keyDown(input, { key: "Enter" }); // no highlight yet -> commitPrimary -> name
  expect(onPick).toHaveBeenCalledWith({ name: "Zoe" });
});

test("Esc closes the dropdown", () => {
  const { input } = setup();
  fireEvent.change(input, { target: { value: "Ma" } });
  expect(screen.getByRole("listbox")).toBeInTheDocument();
  fireEvent.keyDown(input, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
});

test("arrowing onto the Create row morphs the button back to 'Name'", () => {
  setup(3);
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Mari" } }); // options: [Maria, Create "Mari"]
  fireEvent.keyDown(input, { key: "ArrowDown" }); // Maria -> Merge
  expect(
    screen.getByRole("button", { name: /merge into maria/i }),
  ).toBeInTheDocument();
  fireEvent.keyDown(input, { key: "ArrowDown" }); // Create row -> Name
  expect(
    screen.getByRole("button", { name: /name 3 selected/i }),
  ).toBeInTheDocument();
});
