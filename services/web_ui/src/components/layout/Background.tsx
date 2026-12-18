/** Subtle animated grid + drifting neon blobs. CSS animations are disabled by prefers-reduced-motion. */
export function Background() {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="bg-grid absolute -inset-12 animate-drift opacity-80 [mask-image:radial-gradient(ellipse_at_top,black_30%,transparent_75%)]" />
      <div className="absolute -left-40 -top-40 h-[520px] w-[520px] animate-float rounded-full bg-cyan/10 blur-[110px]" />
      <div className="absolute -right-40 top-10 h-[460px] w-[460px] animate-float rounded-full bg-violet/10 blur-[110px] [animation-delay:-8s]" />
      <div className="absolute bottom-[-200px] left-1/3 h-[420px] w-[420px] animate-float rounded-full bg-cyan/5 blur-[120px] [animation-delay:-14s]" />
    </div>
  );
}
