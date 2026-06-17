import { fireEvent, render, screen } from "@testing-library/react";
import { pageRange } from "../../lib/pagination";
import { Pagination } from "../Pagination";

describe("pageRange", () => {
  test("returns every page when the total fits without ellipsis", () => {
    expect(pageRange(1, 5)).toEqual([1, 2, 3, 4, 5]);
  });

  test("ellipsis on the right when near the start", () => {
    expect(pageRange(2, 20)).toEqual([1, 2, 3, 4, 5, "ellipsis", 20]);
  });

  test("ellipsis on the left when near the end", () => {
    expect(pageRange(19, 20)).toEqual([1, "ellipsis", 16, 17, 18, 19, 20]);
  });

  test("ellipsis on both sides in the middle", () => {
    expect(pageRange(10, 20)).toEqual([
      1,
      "ellipsis",
      9,
      10,
      11,
      "ellipsis",
      20,
    ]);
  });
});

describe("Pagination", () => {
  test("renders nothing when there is only one page", () => {
    const { container } = render(
      <Pagination page={1} pages={1} onPageChange={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  test("clicking a page number reports that page", () => {
    const onPageChange = vi.fn();
    render(<Pagination page={1} pages={5} onPageChange={onPageChange} />);
    fireEvent.click(screen.getByRole("button", { name: "3" }));
    expect(onPageChange).toHaveBeenCalledWith(3);
  });

  test("Previous is disabled on the first page; Next advances one page", () => {
    const onPageChange = vi.fn();
    render(<Pagination page={1} pages={5} onPageChange={onPageChange} />);
    expect(screen.getByRole("button", { name: /previous/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /next/i }));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });

  test("Next is disabled on the last page; Previous steps back", () => {
    const onPageChange = vi.fn();
    render(<Pagination page={5} pages={5} onPageChange={onPageChange} />);
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /previous/i }));
    expect(onPageChange).toHaveBeenCalledWith(4);
  });

  test("the current page is marked aria-current", () => {
    render(<Pagination page={2} pages={5} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "2" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
});
