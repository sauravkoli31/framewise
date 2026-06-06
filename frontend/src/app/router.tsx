import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Shell } from "./Shell";
import { Home } from "./Home";
import { Library } from "./Library";
import { VideoDetail } from "./VideoDetail";
import { People } from "./People";

export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "library", element: <Library /> },
      { path: "library/:id", element: <VideoDetail /> },
      { path: "people", element: <People /> },
    ],
  },
];

export const router = createBrowserRouter(routes);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
