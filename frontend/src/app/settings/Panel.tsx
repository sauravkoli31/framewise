export function Panel({
  label,
  title,
  children,
}: {
  label: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="bg-card border border-border rounded-[10px] p-5 space-y-4">
      <div>
        <p className="text-eyebrow mb-0.5">{label}</p>
        <h2 className="font-display text-lg font-bold tracking-tight">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}
