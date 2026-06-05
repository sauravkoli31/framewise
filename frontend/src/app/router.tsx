import { createBrowserRouter, RouterProvider } from "react-router-dom";

export const router = createBrowserRouter([
  { path: "/", element: <div data-testid="home">Framewise</div> },
]);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
