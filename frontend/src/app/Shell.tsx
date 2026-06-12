import { NavLink, Outlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchReviewQueue, qkReview } from "../lib/api/client";
import { JobsIndicator } from "../components/JobsIndicator";
import { Toaster } from "@/components/ui/sonner";
import { Badge } from "@/components/ui/badge";

const link = ({ isActive }: { isActive: boolean }) =>
  `px-2 py-1 rounded ${isActive ? "text-brand" : "text-muted-foreground hover:text-foreground"}`;

function useReviewTotal() {
  const { data } = useQuery({ queryKey: qkReview.summary, queryFn: () => fetchReviewQueue() });
  return data?.total ?? 0;
}

export function Shell() {
  const reviewTotal = useReviewTotal();
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="flex items-center gap-3 px-4 py-3 border-b border-white/10">
        <span className="font-bold text-brand">◢ Framewise</span>
        <nav className="flex gap-1 text-sm">
          <NavLink to="/" end className={link}>Home</NavLink>
          <NavLink to="/library" className={link}>Library</NavLink>
          <NavLink to="/people" className={link}>People</NavLink>
          <NavLink to="/review" className={link}>
            <span className="inline-flex items-center gap-1.5">
              Review
              {reviewTotal > 0 && (
                <Badge
                  data-testid="review-badge"
                  className="min-w-[1.25rem] bg-brand px-1.5 text-xs font-semibold text-black"
                >
                  <span aria-hidden="true">{reviewTotal}</span>
                  <span className="sr-only">{reviewTotal} groups to review</span>
                </Badge>
              )}
            </span>
          </NavLink>
          <NavLink to="/activity" className={link}>Activity</NavLink>
          <NavLink to="/settings" className={link}>Settings</NavLink>
        </nav>
        <JobsIndicator />
      </header>
      <main className="p-4">
        <Outlet />
      </main>
      <Toaster position="bottom-center" />
    </div>
  );
}
