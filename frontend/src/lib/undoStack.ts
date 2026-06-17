export class UndoStack<T> {
  private items: T[] = [];
  private capacity: number;
  constructor(capacity = 20) {
    this.capacity = capacity;
  }
  push(t: T) {
    this.items.push(t);
    if (this.items.length > this.capacity) this.items.shift();
  }
  pop(): T | undefined {
    return this.items.pop();
  }
  get size() {
    return this.items.length;
  }
}
