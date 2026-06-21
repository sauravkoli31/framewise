import { useLocation } from "react-router-dom";

/** Test helper: renders the current MemoryRouter search string into the DOM. */
export function SearchSpy() {
  const loc = useLocation();
  return <div data-testid="search-spy">{loc.search}</div>;
}
