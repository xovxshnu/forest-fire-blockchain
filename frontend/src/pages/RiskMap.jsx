import ForestMap from '../components/ForestMap';

export default function RiskMap() {
  return (
    <div className="space-y-4">
      <div className="cmd-card p-4 sm:p-5">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h1 className="text-xl sm:text-2xl font-display font-bold text-forest-text">Live Forest Risk Map</h1>
            <p className="text-sm text-forest-muted">
              Hybrid basemaps, verified forest locations, risk markers, and forest intelligence.
            </p>
          </div>
        </div>
      </div>
      <ForestMap heightClass="h-[70vh]" minHeight={480} />
    </div>
  );
}