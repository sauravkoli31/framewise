/**
 * Small labeled range control for the preview-tile size on Review / People.
 * Emits the chosen min pixel width; the consumer feeds it to an auto-fill grid.
 */
export function ImageSizeSlider({
  value, onChange, min = 48, max = 200, label = "Image size",
}: {
  value: number;
  onChange: (n: number) => void;
  min?: number;
  max?: number;
  label?: string;
}) {
  return (
    <label className="flex items-center gap-2 text-xs opacity-70 select-none">
      <span className="hidden sm:inline">{label}</span>
      {/* tiny→big glyphs flank the slider so the affordance reads without text */}
      <span aria-hidden className="text-[10px]">▪</span>
      <input
        type="range"
        min={min}
        max={max}
        step={4}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label={label}
        className="w-24 sm:w-32 accent-accent cursor-pointer"
      />
      <span aria-hidden className="text-base leading-none">▪</span>
    </label>
  );
}
