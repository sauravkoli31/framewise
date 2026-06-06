import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Shell } from "./Shell";
import { Home } from "./Home";
import { Library } from "./Library";
import { VideoDetail } from "./VideoDetail";

function PeopleStub() {
  return <div data-testid="people-stub" className="opacity-70">People — coming in Plan 5.</div>;
}

export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "library", element: <Library /> },
      { path: "library/:id", element: <VideoDetail /> },
      { path: "people", element: <PeopleStub /> },
    ],
  },
];

export const router = createBrowserRouter(routes);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
