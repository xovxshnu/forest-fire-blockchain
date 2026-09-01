import { useState, useEffect } from 'react';
import { predict, getZones, getPreventionRecommendation } from '../services/api';
import { normalizeLevel } from '../utils/risk';

export default function RiskPrediction() {
  const [zones, setZones] = useState([]);
  const [selectedZone, setSelectedZone] = useState('');
  const [loading, setLoading] = useState({ predict: false, prevent: false, zones: false });
  const [error, setError] = useState({ predict: null, prevent: null });
  const [prediction, setPrediction] = useState(null);
  const [prevention, setPrevention] = useState(null);
  const [formData, setFormData] = useState({
    day: 15, month: 7, temperature: 35.0, humidity: 30.0,
    windSpeed: 18.0, rain: 0.0, ffmc: 92.0, dmc: 150.0,
    dc: 700.0, isi: 15.0, bui: 160.0
  });

  useEffect(() => {
    const fetchZones = async () => {
      setLoading(p => ({ ...p, zones: true }));
      try {
        const data = await getZones();
        setZones(Array.isArray(data) ? data : []);
      } catch (err) {
        console.error("Failed to load zones", err);
      } finally {
        setLoading(p => ({ ...p, zones: false }));
      }
    };
    fetchZones();
  }, []);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setFormData(prev => ({ ...prev, [name]: parseFloat(value) || 0 }));
  };

  const handlePredict = async (e) => {
    e.preventDefault();
    setLoading(p => ({ ...p, predict: true, prevent: false }));
    setError({ predict: null, prevent: null });
    setPrediction(null);
    setPrevention(null);

    try {
      const payload = { ...formData, wind_speed: formData.windSpeed };
      delete payload.windSpeed;

      const predData = await predict(payload);
      setPrediction(predData);

      if (selectedZone) {
        setLoading(p => ({ ...p, prevent: true }));
        try {
          const prevData = await getPreventionRecommendation(selectedZone);
          setPrevention(prevData);
        } catch (err) {
          setError(p => ({ ...p, prevent: 'Could not load prevention recommendations.' }));
        } finally {
          setLoading(p => ({ ...p, prevent: false }));
        }
      }
    } catch (err) {
      setError(p => ({ ...p, predict: err.message }));
    } finally {
      setLoading(p => ({ ...p, predict: false }));
    }
  };

  const RISK_TEXT = {
    critical: 'text-risk-critical', high: 'text-risk-high',
    moderate: 'text-risk-moderate', low: 'text-risk-low',
  };
  const level = prediction ? normalizeLevel(prediction.riskLevel) : null;

  // Only claim a blockchain audit trail exists when the prediction
  // response itself confirms one was recorded — never assume it.
  const hasBlockchainConfirmation = Boolean(
    prediction && (prediction.blockchainRecordId || prediction.blockchain_record_id || prediction.currentHash)
  );

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl sm:text-3xl font-display font-bold text-forest-text">AI Fire Risk Analysis</h1>
        <p className="mt-1 text-forest-muted">Analyze environmental conditions using the prediction model.</p>
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
        {/* LEFT: inputs */}
        <form onSubmit={handlePredict} className="cmd-card p-6 space-y-6">
          <div>
            <label className="block text-xs font-mono text-forest-muted uppercase mb-1.5">Select Prevention Zone (Optional)</label>
            <select
              value={selectedZone}
              onChange={(e) => setSelectedZone(e.target.value)}
              className="w-full p-3 rounded-lg border border-forest-border bg-forest-bg text-forest-text focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
            >
              <option value="">No Zone Selected</option>
              {zones.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-4">
            {Object.entries(formData).map(([key, value]) => (
              <div key={key}>
                <label className="block text-xs font-mono text-forest-muted uppercase mb-1">{key.replace(/([A-Z])/g, ' $1')}</label>
                <input
                  name={key} type="number" step="any" value={value}
                  onChange={handleChange}
                  className="w-full p-2.5 rounded-lg border border-forest-border bg-forest-bg text-forest-text focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
                  required
                />
              </div>
            ))}
          </div>

          <button
            type="submit"
            disabled={loading.predict}
            className="cmd-button-primary w-full py-3 disabled:opacity-50"
          >
            {loading.predict ? 'Analyzing Conditions…' : 'Run AI Analysis'}
          </button>

          {error.predict && (
            <div className="p-3 text-sm text-risk-critical bg-risk-critical/10 border border-risk-critical/20 rounded-lg">{error.predict}</div>
          )}
        </form>

        {/* RIGHT: result */}
        <div className="space-y-6">
          {!prediction && !loading.predict && (
            <div className="cmd-card p-10 text-center text-forest-muted text-sm">
              Run an analysis to see the AI risk prediction here.
            </div>
          )}

          {prediction && (
            <div className="cmd-card p-6 space-y-6">
              <h2 className="font-display font-semibold text-forest-text text-lg">AI Risk Analysis</h2>
              <div className="flex items-end gap-3">
                <span className={`text-4xl sm:text-5xl font-display font-extrabold ${RISK_TEXT[level] ?? 'text-forest-text'}`}>
                  {prediction.riskLevel ?? 'Not Available'}
                </span>
                <span className="text-forest-muted pb-1 text-sm">RISK LEVEL</span>
              </div>

              <div>
                <div className="flex justify-between text-sm mb-1.5">
                  <span className="text-forest-muted">Fire Probability</span>
                  <span className="text-forest-text font-mono font-semibold">
                    {typeof prediction.fireProbability === 'number' ? `${(prediction.fireProbability * 100).toFixed(1)}%` : 'Not Available'}
                  </span>
                </div>
                <div className="w-full h-2.5 bg-forest-soft rounded-full overflow-hidden">
                  <div
                    className={`h-full ${prediction.predictedClass === 'fire' ? 'bg-risk-high' : 'bg-risk-low'}`}
                    style={{ width: `${(prediction.fireProbability ?? 0) * 100}%` }}
                  />
                </div>
              </div>

              {(level === 'high' || level === 'critical') && (
                <div className="p-4 rounded-lg bg-risk-critical/5 border border-risk-critical/20">
                  <h3 className="text-risk-critical font-semibold mb-1 text-sm">Blockchain Audit Status</h3>
                  <p className="text-sm text-forest-muted">
                    {hasBlockchainConfirmation
                      ? 'This high-risk prediction has an audit record on the blockchain ledger.'
                      : 'No blockchain audit record was returned for this prediction.'}
                  </p>
                </div>
              )}
            </div>
          )}

          {selectedZone && loading.prevent && (
            <div className="cmd-card p-6 text-center text-forest-muted text-sm">Loading prevention plan…</div>
          )}

          {error.prevent && (
            <div className="p-4 text-sm text-risk-critical bg-risk-critical/10 border border-risk-critical/20 rounded-lg">{error.prevent}</div>
          )}

          {prevention && (
            <div className="cmd-card p-6">
              <h2 className="font-display font-semibold text-forest-text text-lg mb-1">Prevention Plan</h2>
              <p className="text-sm text-forest-muted mb-4">Zone: {zones.find(z => z.id === selectedZone)?.name ?? 'Not Available'}</p>
              <div className="space-y-2.5">
                {(prevention.recommended ?? []).map((act, i) => (
                  <div key={i} className="flex gap-3 text-sm text-forest-text">
                    <span className="text-forest-primary font-bold">▹</span>
                    {act}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
