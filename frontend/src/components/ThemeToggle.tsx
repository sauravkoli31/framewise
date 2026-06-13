import { Moon, Sun } from "lucide-react";
import { useTheme } from "../theme/ThemeProvider";

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const dark = theme === "dark";
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label="Toggle light or dark theme"
      aria-pressed={dark}
      className="relative h-[34px] w-[60px] rounded-full border border-hair2 bg-secondary transition-colors"
    >
      <Sun aria-hidden className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
      <Moon aria-hidden className="absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
      <span
        className={`absolute top-[3px] h-[26px] w-[26px] rounded-full bg-foreground transition-transform ${
          dark ? "translate-x-[31px]" : "translate-x-[3px]"
        }`}
      />
    </button>
  );
}
