import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Home } from "./Home";
import { Library } from "./Library";
import { People } from "./People";
import { Review } from "./Review";
import { Settings } from "./Settings";
import { Shell } from "./Shell";
import { VideoDetail } from "./VideoDetail";

export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "library", element: <Library /> },
      { path: "library/:id", element: <VideoDetail /> },
      { path: "people", element: <People /> },
      { path: "review", element: <Review /> },
      { path: "settings", element: <Settings /> },
    ],
  },
];

export const router = createBrowserRouter(routes);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
