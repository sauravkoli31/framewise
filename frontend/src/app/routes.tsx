import { Navigate } from "react-router-dom";
import { Activity } from "./Activity";
import { Home } from "./Home";
import { Library } from "./Library";
import { People } from "./People";
import { PersonDetail } from "./PersonDetail";
import Processing from "./Processing";
import { Review } from "./Review";
import { Shell } from "./Shell";
import { AppearanceSettings } from "./settings/AppearanceSettings";
import { ProcessingSettings } from "./settings/ProcessingSettings";
import { SettingsLayout } from "./settings/SettingsLayout";
import { SourcesSettings } from "./settings/SourcesSettings";
import { SystemSettings } from "./settings/SystemSettings";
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
      { path: "people/:id", element: <PersonDetail /> },
      { path: "review", element: <Review /> },
      {
        path: "settings",
        element: <SettingsLayout />,
        children: [
          { index: true, element: <Navigate to="appearance" replace /> },
          { path: "appearance", element: <AppearanceSettings /> },
          { path: "sources", element: <SourcesSettings /> },
          { path: "processing", element: <ProcessingSettings /> },
          { path: "system", element: <SystemSettings /> },
        ],
      },
      { path: "activity", element: <Activity /> },
      { path: "processing", element: <Processing /> },
    ],
  },
];
