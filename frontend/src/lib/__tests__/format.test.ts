import { describe, expect, test } from "vitest";
import { formatContainer } from "../format";

describe("formatContainer", () => {
  test("uses the file extension, uppercased", () => {
    expect(formatContainer("clip.mp4", "mov,mp4,m4a,3gp,3g2,mj2")).toBe("MP4");
  });

  test("prefers a clean extension over ffprobe's comma-listed container name", () => {
    expect(formatContainer("movie.mkv", "matroska,webm")).toBe("MKV");
  });

  test("falls back to the first container token when the filename has no extension", () => {
    expect(formatContainer("noext", "mov,mp4,m4a,3gp,3g2,mj2")).toBe("MOV");
  });

  test("returns null when neither extension nor container is known", () => {
    expect(formatContainer("noext", null)).toBeNull();
    expect(formatContainer(null, undefined)).toBeNull();
  });
});
