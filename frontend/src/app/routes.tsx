import { Navigate } from "react-router-dom";
import { RouteErrorBoundary } from "../components/ErrorBoundary";
import { Activity } from "./Activity";
import { Home } from "./Home";
import { Library } from "./Library";
import { People } from "./People";
import { PersonDetail } from "./PersonDetail";
import Processing from "./Processing";
import { Review } from "./Review";
import { Shell } from "./Shell";
import { AppearanceSettings } from "./settings/AppearanceSettings";
import { FaceDebug } from "./settings/FaceDebug";
import { ProcessingSettings } from "./settings/ProcessingSettings";
import { SettingsLayout } from "./settings/SettingsLayout";
import { SourcesSettings } from "./settings/SourcesSettings";
import { SystemSettings } from "./settings/SystemSettings";
import { VideoDetail } from "./VideoDetail";

// Each page route gets its own errorElement so a render crash on one page
// swaps out just that page (React Router renders errorElement in place of
// the route that threw) instead of losing the whole Shell layout — the nav
// (and, within settings, the settings sidebar) stays mounted and usable.
export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      {
        index: true,
        element: <Home />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "library",
        element: <Library />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "library/:id",
        element: <VideoDetail />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "people",
        element: <People />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "people/:id",
        element: <PersonDetail />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "review",
        element: <Review />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "settings",
        element: <SettingsLayout />,
        errorElement: <RouteErrorBoundary />,
        children: [
          { index: true, element: <Navigate to="appearance" replace /> },
          {
            path: "appearance",
            element: <AppearanceSettings />,
            errorElement: <RouteErrorBoundary />,
          },
          {
            path: "sources",
            element: <SourcesSettings />,
            errorElement: <RouteErrorBoundary />,
          },
          {
            path: "processing",
            element: <ProcessingSettings />,
            errorElement: <RouteErrorBoundary />,
          },
          {
            path: "system",
            element: <SystemSettings />,
            errorElement: <RouteErrorBoundary />,
          },
          {
            path: "face-debug",
            element: <FaceDebug />,
            errorElement: <RouteErrorBoundary />,
          },
        ],
      },
      {
        path: "activity",
        element: <Activity />,
        errorElement: <RouteErrorBoundary />,
      },
      {
        path: "processing",
        element: <Processing />,
        errorElement: <RouteErrorBoundary />,
      },
    ],
  },
];
