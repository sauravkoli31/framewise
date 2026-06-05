export class UndoStack<T> {
  private items: T[] = [];
  constructor(private capacity = 20) {}
  push(t: T) { this.items.push(t); if (this.items.length > this.capacity) this.items.shift(); }
  pop(): T | undefined { return this.items.pop(); }
  get size() { return this.items.length; }
}
