import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Shell } from "./Shell";

export const router = createBrowserRouter([
  {
    path: "/",
    element: (
      <Shell>
        <div data-testid="home">Framewise</div>
      </Shell>
    ),
  },
]);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
