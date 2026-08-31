import { NavLink, Outlet } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Toaster } from "@/components/ui/sonner";
import { Brandmark } from "../components/Brandmark";
import { JobsIndicator } from "../components/JobsIndicator";
import { RecentActionsTray } from "../components/RecentActionsTray";
import { ThemeToggle } from "../components/ThemeToggle";
import { useReviewTotal } from "../hooks/queries/review";
import { LiveIdentityProvider } from "../state/LiveIdentityContext";

// active underline sits on the header's bottom border: py-4 (16px) + 1px border + 2px
const link = ({ isActive }: { isActive: boolean }) =>
  `relative py-1.5 text-[15px] transition-colors ${
    isActive
      ? "text-foreground font-medium after:absolute after:inset-x-0 after:-bottom-[19px] after:h-0.5 after:bg-primary"
      : "text-muted-foreground hover:text-foreground"
  }`;

export function Shell() {
  return (
    <LiveIdentityProvider>
      <ShellContent />
    </LiveIdentityProvider>
  );
}

function ShellContent() {
  const reviewTotal = useReviewTotal();
  return (
    <div className="relative min-h-screen bg-background text-foreground">
      <div className="fw-glow" />
      <div className="fw-grain" />
      <header className="sticky top-0 z-20 flex items-center gap-8 border-b border-border bg-background/80 px-8 py-4 backdrop-blur-md">
        <span className="flex items-center gap-2 font-display text-[20px] font-extrabold tracking-tight">
          <Brandmark className="text-primary" /> Framewise
        </span>
        <nav className="flex gap-7">
          <NavLink to="/" end className={link}>
            Home
          </NavLink>
          <NavLink to="/library" className={link}>
            Library
          </NavLink>
          <NavLink to="/people" className={link}>
            People
          </NavLink>
          <NavLink to="/review" className={link}>
            <span className="inline-flex items-center gap-1.5">
              Review
              {reviewTotal > 0 && (
                <Badge
                  data-testid="review-badge"
                  className="min-w-[1.25rem] bg-primary px-1.5 text-[13px] font-semibold text-primary-foreground"
                >
                  <span aria-hidden="true">{reviewTotal}</span>
                  <span className="sr-only">
                    {reviewTotal} groups to review
                  </span>
                </Badge>
              )}
            </span>
          </NavLink>
          <NavLink to="/activity" className={link}>
            Activity
          </NavLink>
          <NavLink to="/processing" className={link}>
            Processing
          </NavLink>
          <NavLink to="/settings" className={link}>
            Settings
          </NavLink>
        </nav>
        <div className="ml-auto flex items-center gap-4">
          <JobsIndicator />
          <ThemeToggle />
        </div>
      </header>
      <main className="relative z-10 mx-auto max-w-[1240px] px-8 py-8">
        <Outlet />
      </main>
      <Toaster position="bottom-center" />
      <RecentActionsTray />
    </div>
  );
}
