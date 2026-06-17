import { UndoStack } from "../undoStack";

test("undo stack pops tokens LIFO", () => {
  const s = new UndoStack<string>(2);
  s.push("a");
  s.push("b");
  s.push("c"); // capacity 2 -> drops "a"
  expect(s.pop()).toBe("c");
  expect(s.pop()).toBe("b");
  expect(s.pop()).toBeUndefined();
});
