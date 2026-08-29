import { QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { router } from "./app/router";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { queryClient } from "./lib/query";
import { RecentActionsProvider } from "./state/RecentActionsContext";
import { ThemeProvider } from "./theme/ThemeProvider";
import "@fontsource-variable/schibsted-grotesk";
import "@fontsource-variable/hanken-grotesk";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {/* Last-resort net: catches anything that escapes the router's own
        per-route errorElements (see app/routes.tsx), e.g. errors thrown by
        ThemeProvider/QueryClientProvider or RouterProvider itself. */}
    <ErrorBoundary>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <RecentActionsProvider>
            <RouterProvider router={router} />
          </RecentActionsProvider>
        </QueryClientProvider>
      </ThemeProvider>
    </ErrorBoundary>
  </React.StrictMode>,
);
