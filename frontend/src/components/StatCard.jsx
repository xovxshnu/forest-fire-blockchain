export default function StatCard({ label, value, sub, accent, icon, iconBg }) {
  return (
    <div className="bg-white rounded-xl border border-forest-border p-5 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all duration-200">
      <div className="flex items-start justify-between">
        <p className="text-xs uppercase tracking-wider text-forest-muted font-mono font-semibold">{label}</p>
        {icon && (
          <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-base ${iconBg ?? 'bg-forest-soft'}`}>
            {icon}
          </span>
        )}
      </div>
      <p className={`mt-2 text-3xl font-display font-extrabold ${accent ?? 'text-forest-text'}`}>{value}</p>
      {sub && <p className="mt-1.5 text-sm text-forest-muted font-medium">{sub}</p>}
    </div>
  )
}

