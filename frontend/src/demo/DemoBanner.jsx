// Permanent notice on every screen of the static demo build.
export default function DemoBanner() {
  return (
    <div
      role="note"
      style={{ bottom: 0 }}
      className="fixed inset-x-0 z-[4000] flex h-11 items-center justify-center gap-x-2 bg-forest-deep px-3 text-center text-[11px] leading-tight text-emerald-50 sm:text-xs"
    >
      <span>Live demo with sample data. The full system runs with the FastAPI backend.</span>
      <a
        href="https://github.com/xovxshnu/forest-fire-blockchain"
        target="_blank"
        rel="noopener noreferrer"
        className="shrink-0 font-semibold underline"
      >
        View code
      </a>
    </div>
  )
}
