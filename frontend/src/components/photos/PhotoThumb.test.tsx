import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { ReferenceDetail } from "@/lib/api/models";
import { PhotoThumb } from "./PhotoThumb";

const SHA = "abcdef1234567890";

function makeRef(over: Partial<ReferenceDetail> = {}): ReferenceDetail {
  return {
    status: "ready",
    crop_sha: null,
    image_sha: SHA,
    bbox: null,
    image_w: null,
    image_h: null,
    det_score: 0.99,
    quality_flags: 0,
    faces_detected: 1,
    failure_reason: null,
    ...over,
  };
}

it("renders the full reference image at the expected artifact URL", () => {
  render(<PhotoThumb reference={makeRef()} />);
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    `/api/artifacts/reference/${SHA}`,
  );
});

it("positions the face-box overlay using percentage math", () => {
  // bbox=[64,48,192,240], image_w=640, image_h=480
  // left  = 64/640*100  = 10%
  // top   = 48/480*100  = 10%
  // width = (192-64)/640*100 = 128/640*100 = 20%
  // height= (240-48)/480*100 = 192/480*100 = 40%
  render(
    <PhotoThumb
      reference={makeRef({
        bbox: [64, 48, 192, 240],
        image_w: 640,
        image_h: 480,
      })}
    />,
  );
  const box = screen.getByTestId("face-box");
  expect(box).toHaveStyle({
    left: "10%",
    top: "10%",
    width: "20%",
    height: "40%",
  });
  expect(box).toHaveAttribute("aria-hidden", "true");
});

it("does not render a face-box when bbox is null", () => {
  render(<PhotoThumb reference={makeRef({ bbox: null })} />);
  expect(screen.queryByTestId("face-box")).not.toBeInTheDocument();
});

it("does not render a face-box when image dimensions are null", () => {
  render(
    <PhotoThumb
      reference={makeRef({
        bbox: [0, 0, 100, 100],
        image_w: null,
        image_h: null,
      })}
    />,
  );
  expect(screen.queryByTestId("face-box")).not.toBeInTheDocument();
});
