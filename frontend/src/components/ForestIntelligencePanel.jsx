import React, { useState, useEffect } from 'react';
import RiskBadge from './RiskBadge';
import { pct, normalizeLevel } from '../utils/risk';
import { getMonitoringHistory, getFireCorrelations } from '../services/api';

function TrendTrace({ history, level }) {
  const w = 220, h = 56
  if (!Array.isArray(history) || history.length < 2) return null;
  const points = history.map(r => r.riskScore).filter((v) => typeof v === 'number');
  if (points.length < 2) return null;
  const max = Math.max(...points), min = Math.min(...points)
  const range = max - min || 1
  const coords = points
    .map((p, i) => {
      const x = (i / (points.length - 1)) * w
      const y = h - ((p - min) / range) * h
      return `${x},${y}`
    })
    .join(' ')
  const strokeColor = {
    low: '#22C55E',
    moderate: '#EAB308',
    high: '#F97316',
    critical: '#EF4444',
    unknown: '#9CA3AF',
  }[level] || '#22C55E';

  return (
    <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="opacity-90">
      <polyline points={coords} fill="none" stroke={strokeColor} strokeWidth="2" />
    </svg>
  )
}

function Field({ label, value, unit }) {
  const hasValue = value !== undefined && value !== null && value !== ''
  return (
    <div className="bg-forest-soft/60 p-3 rounded-lg">
      <p className="text-[11px] uppercase tracking-wide text-forest-muted font-mono">{label}</p>
      <p className="text-forest-text font-semibold">
        {hasValue ? `${value}${unit ?? ''}` : <span className="text-forest-muted font-normal text-sm">Not Available</span>}
      </p>
    </div>
  )
}

function ProvenanceRow({ label, value, href }) {
  return (
    <div className="flex items-start justify-between gap-3 py-1.5 border-b border-forest-border/50 last:border-0">
      <span className="text-[10px] uppercase tracking-wide text-forest-muted font-mono pt-0.5 shrink-0">{label}</span>
      {href ? (
        <a href={href} target="_blank" rel="noreferrer" className="text-sm text-forest-primary font-semibold break-all text-right hover:underline">
          {value} ↗
        </a>
      ) : (
        <span className="text-sm text-forest-text font-medium text-right">{value}</span>
      )}
    </div>
  );
}

export default function ForestIntelligencePanel({ zone, onClose }) {
  const [history, setHistory] = useState([]);
  const [historyState, setHistoryState] = useState('loading');
  const [satelliteFires, setSatelliteFires] = useState([]);
  const [satelliteState, setSatelliteState] = useState('loading');

  useEffect(() => {
    if (!zone) return;
    setHistoryState('loading');
    getMonitoringHistory(zone.id)
      .then((data) => {
        setHistory(Array.isArray(data) ? data : []);
        setHistoryState('ready');
      })
      .catch((err) => {
        console.error(err);
        setHistoryState('error');
      });
  }, [zone]);

  // Satellite fire activity correlated to THIS forest: one bounded bulk
  // request (GET /fires/correlations), filtered to detections whose nearest
  // forest matches this zone. Nothing is shown unless the API established it.
  useEffect(() => {
    if (!zone) return;
    let cancelled = false;
    setSatelliteState('loading');
    setSatelliteFires([]);
    const forestKey = zone.forestId ?? zone.id;
    getFireCorrelations({ limit: 30 })
      .then((list) => {
        if (cancelled) return;
        const arr = Array.isArray(list) ? list : [];
        const relevant = arr.filter((c) =>
          c.nearestForest &&
          (c.nearestForest.forestId === forestKey || c.nearestForest.forestName === zone.name)
        );
        setSatelliteFires(relevant);
        setSatelliteState('ready');
      })
      .catch((err) => {
        console.error(err);
        if (!cancelled) setSatelliteState('error');
      });
    return () => { cancelled = true; };
  }, [zone]);

  if (!zone) return null;

  const level = normalizeLevel(zone.level)
  const factors = Array.isArray(zone.factors) ? zone.factors : []
  const coords = zone.lat != null && zone.lng != null
    ? `${zone.lat.toFixed(4)}° N, ${zone.lng.toFixed(4)}° E`
    : 'Not Available'
  const areaText = zone.areaHectares
    ? `${Math.round(zone.areaHectares).toLocaleString()} ha (${(zone.areaHectares / 100).toLocaleString()} km²)`
    : 'Not Available'

  return (
    <div className="absolute inset-x-0 bottom-0 z-[1000] max-h-[78vh] overflow-y-auto rounded-t-2xl border border-b-0 border-forest-border bg-white p-5 shadow-2xl sm:inset-x-auto sm:left-auto sm:right-0 sm:top-0 sm:bottom-auto sm:h-full sm:max-h-none sm:w-96 sm:rounded-none sm:border-l sm:border-t-0">
      {/* Mobile drag handle */}
      <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-gray-300 sm:hidden" />

      <div className="flex justify-between items-start mb-5">
        <div className="min-w-0">
          <p className="text-[11px] font-mono text-forest-muted">ZONE {zone.id}</p>
          <h2 className="text-xl font-display font-bold text-forest-text truncate">{zone.name ?? 'Unnamed Zone'}</h2>
          <p className="text-sm text-forest-muted">
            {zone.state || zone.district ? `${zone.district ?? ''}${zone.district && zone.state ? ', ' : ''}${zone.state ?? ''}` : 'Location not available'}
          </p>
        </div>
        <button onClick={onClose} className="text-forest-muted hover:text-forest-text shrink-0 p-1 rounded-lg hover:bg-forest-bg" aria-label="Close panel">✕</button>
      </div>

      <div className="flex justify-between items-center mb-5 cmd-card p-4">
        <RiskBadge level={level} />
        <div className="text-right">
          <p className="font-mono text-2xl font-semibold text-forest-text">{pct(zone.riskScore)}</p>
          <p className="text-xs text-forest-muted">fire probability</p>
        </div>
      </div>

      {/* Data provenance — the geographic intelligence core of this step */}
      {zone.is_real_forest ? (
        <div className="mb-5">
          <h4 className="text-sm font-semibold text-forest-text mb-1.5">Data Provenance</h4>
          <div className="rounded-lg border border-forest-border divide-y divide-forest-border/50">
            {zone.protectedAreaType && (
              <div className="px-3 py-2.5">
                <p className="text-[10px] uppercase tracking-wide text-forest-muted font-mono mb-0.5">Protected Area Type</p>
                <p className="text-sm text-forest-text font-semibold">{zone.protectedAreaType}</p>
              </div>
            )}
            {zone.geoCoordinateType && <ProvenanceRow label="Coordinate Basis" value={zone.geoCoordinateType} />}
            <ProvenanceRow label="Coordinates" value={coords} />
            <ProvenanceRow label="Area" value={areaText} />
            {zone.established && <ProvenanceRow label="Established" value={String(zone.established)} />}
            <ProvenanceRow label="Data Source" value={zone.source ?? 'Not Available'} href={zone.sourceUrl} />
            <ProvenanceRow label="Last Updated" value={zone.sourceUpdatedAt ?? 'Not Available'} />
            <ProvenanceRow
              label="Boundary"
              value={zone.boundary ? 'Available (GeoJSON)' : 'Boundary not available'}
              href={zone.boundary ? undefined : zone.boundarySource}
            />
          </div>
        </div>
      ) : (
        <div className="mb-5 rounded-lg border border-forest-border bg-forest-bg/60 p-3 text-sm text-forest-muted">
          Demo telemetry zone — location, area and source data are not available for these simulated zones.
        </div>
      )}

      <div className="mb-5">
        <h4 className="text-sm font-semibold text-forest-text mb-2">Risk Trend</h4>
        {historyState === 'loading' && <p className="text-xs text-forest-muted">Loading trend…</p>}
        {historyState === 'error' && <p className="text-xs text-forest-muted">Trend data unavailable.</p>}
        {historyState === 'ready' && (history.length < 2
          ? <p className="text-xs text-forest-muted">Not enough scan history yet to show a trend.</p>
          : <TrendTrace history={history} level={level} />)}
      </div>

      <div className="mb-5">
        <h4 className="text-sm font-semibold text-forest-text mb-2">Current Conditions</h4>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Temperature" value={zone.temperature} unit="°C" />
          <Field label="Humidity" value={zone.humidity} unit="%" />
          <Field label="Wind Speed" value={zone.windSpeed} unit=" km/h" />
          <Field label="Rainfall" value={zone.rainfall} unit=" mm" />
        </div>
      </div>

      <div className="mb-5">
        <h4 className="text-sm font-semibold text-forest-text mb-2">Monitoring</h4>
        <div className="cmd-card p-3 flex items-center justify-between">
          <span className="text-sm text-forest-muted">Status</span>
          {zone.is_real_forest ? (
            <span className="text-sm font-semibold text-gray-500" title="No telemetry sensors deployed yet for this forest.">
              No telemetry — unavailable
            </span>
          ) : (
            <span className={`text-sm font-semibold ${zone.monitoringEnabled ? 'text-forest-primary' : 'text-forest-muted'}`}>
              {zone.monitoringEnabled === undefined ? 'Not Available' : zone.monitoringEnabled ? 'Enabled' : 'Disabled'}
            </span>
          )}
        </div>
      </div>

      <div className="mb-5">
        <h4 className="text-sm font-semibold text-forest-text mb-2">Satellite Fire Activity</h4>
        {satelliteState === 'loading' && (
          <p className="text-xs text-forest-muted">Loading satellite detections…</p>
        )}
        {satelliteState === 'error' && (
          <p className="text-xs text-forest-muted">Satellite fire data unavailable.</p>
        )}
        {satelliteState === 'ready' && satelliteFires.length === 0 && (
          <p className="text-xs text-forest-muted">
            No satellite detections available for this query.
          </p>
        )}
        {satelliteState === 'ready' && satelliteFires.length > 0 && (
          <div className="space-y-2">
            {satelliteFires.slice(0, 5).map((item) => (
              <div
                key={item.fireId}
                className="rounded-lg border border-forest-border/60 bg-forest-soft/40 p-2.5"
              >
                <p className="text-[10px] uppercase tracking-wide text-forest-muted font-mono mb-1">
                  NASA FIRMS · {item.correlationLevel} correlation
                </p>
                <p className="text-xs text-forest-text">
                  Distance <span className="font-mono font-semibold">{item.distanceKm}</span> km
                </p>
                <p className="text-xs text-forest-muted">
                  Detected{' '}
                  {item.fire?.detectedAt ? new Date(item.fire.detectedAt).toLocaleString() : 'time unknown'}
                  {' · '}Confidence {item.fire?.confidence ?? 'n/a'}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {factors.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-forest-text mb-2">Contributing Factors</h4>
          <ul className="text-sm text-forest-text space-y-1.5">
            {factors.map((f, i) => (
              <li key={i} className="flex justify-between border-b border-forest-border/60 pb-1.5 last:border-0">
                <span className="text-forest-muted">{f.label}</span>
                <span className="font-mono font-semibold">{f.value}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}