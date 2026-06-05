import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Shell } from "./Shell";
import { Home } from "./Home";

export const router = createBrowserRouter([
  {
    path: "/",
    element: (
      <Shell>
        <Home />
      </Shell>
    ),
  },
]);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
