import { RotateCcw, TriangleAlertIcon } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode, useEffect } from "react";
import { isRouteErrorResponse, useRouteError } from "react-router-dom";
import { Button } from "@/components/ui/button";

/**
 * Presentational fallback shared by the class ErrorBoundary below and by
 * router-level errorElements (see app/routes.tsx). Kept dependency-free so
 * it can render even if the error was caused by app state/context breaking.
 */
export function ErrorFallback({
  message,
  onRetry,
  retryLabel = "Try again",
}: {
  message?: string;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div
      role="alert"
      data-testid="error-fallback"
      className="flex flex-col items-center gap-3 rounded-2xl border border-border bg-tile px-8 py-16 text-center"
    >
      <TriangleAlertIcon className="size-8 text-destructive" />
      <p className="text-lg font-medium">Something went wrong</p>
      <p className="max-w-sm text-sm text-muted-foreground">
        {message ??
          "This part of the app hit an unexpected error. You can try again, or reload the page."}
      </p>
      <div className="mt-2 flex items-center gap-2">
        {onRetry && (
          <Button type="button" size="sm" onClick={onRetry}>
            <RotateCcw /> {retryLabel}
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => window.location.reload()}
        >
          Reload page
        </Button>
      </div>
    </div>
  );
}

/**
 * Last-resort React error boundary. Catches render-time exceptions thrown
 * anywhere in its subtree and shows a fallback instead of letting the crash
 * unmount the surrounding tree (in main.tsx, that surrounding tree is the
 * entire app). See app/routes.tsx for the complementary per-route
 * errorElements, which contain page-level crashes without losing the Shell
 * nav in the first place.
 */
export class ErrorBoundary extends Component<
  { children: ReactNode; onReset?: () => void },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("ErrorBoundary caught an error:", error, info.componentStack);
  }

  reset = () => {
    this.props.onReset?.();
    this.setState({ error: null });
  };

  render() {
    if (this.state.error) {
      // Deliberately generic: the raw error (visible in componentDidCatch's
      // console.error above) may contain internals we don't want on screen.
      return <ErrorFallback onRetry={this.reset} />;
    }
    return this.props.children;
  }
}

/**
 * errorElement for the routes in app/routes.tsx. React Router renders this
 * in place of whichever route (or nested route) threw, so pairing it with
 * each page route keeps the Shell nav (and, for settings, the settings
 * sidebar) mounted and usable instead of losing the whole layout.
 */
export function RouteErrorBoundary() {
  const error = useRouteError();

  useEffect(() => {
    console.error("Route error boundary caught an error:", error);
  }, [error]);

  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : undefined;

  return <ErrorFallback message={message} />;
}
