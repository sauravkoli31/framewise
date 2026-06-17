// Apply a local change immediately; caller awaits the server and rolls back on error.
export async function optimistic<T>(args: {
  apply: () => void;
  rollback: () => void;
  commit: () => Promise<T>;
}): Promise<T> {
  args.apply();
  try {
    return await args.commit();
  } catch (e) {
    args.rollback();
    throw e;
  }
}
