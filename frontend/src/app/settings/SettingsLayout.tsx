import { Activity, Cpu, FolderOpen, Palette } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

const CATEGORIES = [
  { to: "appearance", label: "Appearance", icon: Palette },
  { to: "sources", label: "Sources", icon: FolderOpen },
  { to: "processing", label: "Processing", icon: Cpu },
  { to: "system", label: "System", icon: Activity },
] as const;

const navLink = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-2.5 whitespace-nowrap rounded-lg border-l-2 px-3 py-2 text-sm transition-colors ${
    isActive
      ? "border-primary font-medium text-foreground"
      : "border-transparent text-muted-foreground hover:bg-muted/50 hover:text-foreground"
  }`;

export function SettingsLayout() {
  return (
    <div className="flex flex-col gap-8 md:flex-row md:gap-10">
      <aside className="md:w-[200px] md:shrink-0">
        <div className="md:sticky md:top-24">
          <div className="mb-4">
            <p className="text-eyebrow mb-1">Configuration</p>
            <h1 className="font-display text-2xl font-bold tracking-tight">
              Settings
            </h1>
          </div>
          <nav className="flex gap-1 overflow-x-auto md:flex-col md:overflow-visible">
            {CATEGORIES.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} className={navLink}>
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {label}
              </NavLink>
            ))}
          </nav>
        </div>
      </aside>
      <div className="min-w-0 flex-1 md:max-w-2xl">
        <Outlet />
      </div>
    </div>
  );
}
