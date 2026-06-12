import { Shell } from "./Shell";
import { Home } from "./Home";
import { Library } from "./Library";
import { VideoDetail } from "./VideoDetail";
import { People } from "./People";
import { Settings } from "./Settings";
import { Review } from "./Review";
import { Activity } from "./Activity";
import Processing from "./Processing";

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
      { path: "activity", element: <Activity /> },
      { path: "processing", element: <Processing /> },
    ],
  },
];
