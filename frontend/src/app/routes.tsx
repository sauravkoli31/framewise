import { Activity } from "./Activity";
import { Home } from "./Home";
import { Library } from "./Library";
import { People } from "./People";
import { PersonDetail } from "./PersonDetail";
import Processing from "./Processing";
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
      { path: "people/:id", element: <PersonDetail /> },
      { path: "review", element: <Review /> },
      { path: "settings", element: <Settings /> },
      { path: "activity", element: <Activity /> },
      { path: "processing", element: <Processing /> },
    ],
  },
];
