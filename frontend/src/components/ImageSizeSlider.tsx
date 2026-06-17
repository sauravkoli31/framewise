import { Slider } from "@/components/ui/slider";

/**
 * Small labeled range control for the preview-tile size on Review / People.
 * Emits the chosen min pixel width; the consumer feeds it to an auto-fill grid.
 */
export function ImageSizeSlider({
  value,
  onChange,
  min = 48,
  max = 200,
  label = "Image size",
}: {
  value: number;
  onChange: (n: number) => void;
  min?: number;
  max?: number;
  label?: string;
}) {
  return (
    <div className="flex items-center gap-2 text-[13px] text-muted-foreground select-none">
      <span className="hidden sm:inline">{label}</span>
      {/* tiny→big glyphs flank the slider so the affordance reads without text */}
      <span aria-hidden className="text-[10px]">
        ▪
      </span>
      <Slider
        min={min}
        max={max}
        step={4}
        value={[value]}
        onValueChange={([v]) => onChange(v)}
        aria-label={label}
        className="w-24 sm:w-32"
      />
      <span aria-hidden className="text-base leading-none">
        ▪
      </span>
    </div>
  );
}
