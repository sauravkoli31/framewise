import { NavLink, Outlet } from "react-router-dom";
import { JobsDrawerProvider, JobsDrawerSlot } from "../components/JobsDrawer";
import { JobsIndicator } from "../components/JobsIndicator";

const link = ({ isActive }: { isActive: boolean }) =>
  `px-2 py-1 rounded ${isActive ? "text-accent" : "opacity-70 hover:opacity-100"}`;

export function Shell() {
  return (
    <JobsDrawerProvider>
      <div className="min-h-screen bg-bg text-white">
        <header className="flex items-center gap-3 px-4 py-3 border-b border-white/10">
          <span className="font-bold text-accent">◢ Framewise</span>
          <nav className="flex gap-1 text-sm">
            <NavLink to="/" end className={link}>Home</NavLink>
            <NavLink to="/library" className={link}>Library</NavLink>
            <NavLink to="/people" className={link}>People</NavLink>
            <NavLink to="/review" className={link}>Review</NavLink>
            <NavLink to="/settings" className={link}>Settings</NavLink>
          </nav>
          <JobsIndicator />
        </header>
        <main className="p-4">
          <Outlet />
        </main>
        <JobsDrawerSlot />
      </div>
    </JobsDrawerProvider>
  );
}
