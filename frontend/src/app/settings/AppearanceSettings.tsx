import { ThemeToggle } from "../../components/ThemeToggle";
import { Panel } from "./Panel";

export function AppearanceSettings() {
  return (
    <Panel label="Appearance" title="Theme">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-sm font-medium">Color theme</p>
          <p className="text-meta mt-0.5">
            Switch between light and dark mode.
          </p>
        </div>
        <ThemeToggle />
      </div>
    </Panel>
  );
}
