import { vi } from "vitest";
import { optimistic } from "../optimistic";

test("success path: apply called, commit resolves, returns commit value, rollback NOT called", async () => {
  const apply = vi.fn();
  const rollback = vi.fn();
  const commit = vi.fn().mockResolvedValue("committed");

  const result = await optimistic({ apply, rollback, commit });

  expect(apply).toHaveBeenCalledOnce();
  expect(commit).toHaveBeenCalledOnce();
  expect(rollback).not.toHaveBeenCalled();
  expect(result).toBe("committed");
});

test("failure path: commit rejects, rollback IS called, error rethrows", async () => {
  const apply = vi.fn();
  const rollback = vi.fn();
  const err = new Error("server error");
  const commit = vi.fn().mockRejectedValue(err);

  await expect(optimistic({ apply, rollback, commit })).rejects.toThrow(
    "server error",
  );

  expect(apply).toHaveBeenCalledOnce();
  expect(rollback).toHaveBeenCalledOnce();
});
