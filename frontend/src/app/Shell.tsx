import { type ReactNode } from "react";
import { JobsDrawerProvider, JobsDrawerSlot } from "../components/JobsDrawer";

export function Shell({ children }: { children: ReactNode }) {
  return (
    <JobsDrawerProvider>
      <div className="min-h-screen bg-bg text-white">
        <header className="flex items-center gap-3 px-4 py-3 border-b border-white/10">
          <span className="font-bold text-accent">◢ Framewise</span>
          <nav className="flex gap-2 text-sm opacity-80">
            <a href="/">Home</a><a href="/library">Library</a><a href="/people">People</a>
          </nav>
        </header>
        <main className="p-4">{children}</main>
        <JobsDrawerSlot />
      </div>
    </JobsDrawerProvider>
  );
}
