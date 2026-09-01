import React, { useState, useEffect } from 'react';
import { getMonitoringStatus, getAlerts, getActiveIncidents } from '../services/api';

export default function DashboardHeader({ onMenuClick }) {
  const [timeStr, setTimeStr] = useState('');
  const [dateStr, setDateStr] = useState('');
  const [monitoringStatus, setMonitoringStatus] = useState({ state: 'loading', text: 'Checking status...' });
  const [intervalSeconds, setIntervalSeconds] = useState(null);
  const [alertCount, setAlertCount] = useState(null);
  const [activeIncidentCount, setActiveIncidentCount] = useState(null);

  // Live Clock Update
  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      setTimeStr(now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }));
      setDateStr(now.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }));
    };
    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  // Monitoring Status Poll
  useEffect(() => {
    let isMounted = true;
    const checkStatus = async () => {
      try {
        const data = await getMonitoringStatus();
        if (isMounted) {
          setIntervalSeconds(data.interval_seconds ?? null);
          if (data.running) {
            setMonitoringStatus({ state: 'active', text: 'AUTOMATIC MONITORING: ACTIVE' });
          } else {
            setMonitoringStatus({ state: 'inactive', text: 'AUTOMATIC MONITORING: INACTIVE' });
          }
        }
      } catch (err) {
        if (isMounted) {
          setMonitoringStatus({ state: 'unavailable', text: 'Monitoring Status Unavailable' });
        }
      }
    };

    // Check alerts count
    const checkAlerts = async () => {
      try {
        const data = await getAlerts();
        if (Array.isArray(data) && isMounted) {
          setAlertCount(data.length);
        }
      } catch (e) {
        // silent fallback
      }
    };

    // Check active incident count — real records only (GET /incidents/active).
    const checkIncidents = async () => {
      try {
        const data = await getActiveIncidents();
        if (isMounted) {
          setActiveIncidentCount(Array.isArray(data) ? data.length : 0);
        }
      } catch (e) {
        if (isMounted) setActiveIncidentCount(null);
      }
    };

    checkStatus();
    checkAlerts();
    checkIncidents();
    const interval = setInterval(() => {
      checkStatus();
      checkIncidents();
    }, 15000);
    return () => clearInterval(interval);
  }, []);

  return (
    <header className="mb-6 bg-white border border-forest-border rounded-2xl p-4 sm:p-5 shadow-sm transition-all">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        
        {/* Left Side: Title & Subtitle + Mobile Toggle */}
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-3">
            {/* Mobile Sidebar Hamburger Toggle */}
            <button
              onClick={onMenuClick}
              className="p-2 rounded-xl border border-forest-border text-forest-text hover:bg-forest-soft/30 lg:hidden focus:outline-none"
              aria-label="Open Navigation Menu"
            >
              <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>

            <div>
              <h1 className="text-xl sm:text-2xl lg:text-3xl font-extrabold font-display tracking-tight text-forest-text">
                FOREST FIRE MONITORING SYSTEM
              </h1>
              <p className="mt-0.5 text-xs sm:text-sm font-medium text-forest-muted">
                AI-powered environmental intelligence and blockchain-secured monitoring
              </p>
            </div>
          </div>
        </div>

        {/* Center / Status Badge */}
        <div className="flex items-center">
          {monitoringStatus.state === 'active' && (
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold font-mono tracking-wide shadow-2xs">
              <span className="relative flex h-2.5 w-2.5">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-500 opacity-75"></span>
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-600"></span>
              </span>
              🟢 AUTOMATIC MONITORING: ACTIVE
              {intervalSeconds && <span className="text-emerald-600/70 font-normal">· every {intervalSeconds}s</span>}
            </div>
          )}

          {monitoringStatus.state === 'inactive' && (
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 text-xs font-semibold font-mono tracking-wide">
              <span className="h-2.5 w-2.5 rounded-full bg-amber-500"></span>
              🟡 AUTOMATIC MONITORING: INACTIVE
            </div>
          )}

          {monitoringStatus.state === 'unavailable' && (
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-gray-100 border border-gray-300 text-gray-700 text-xs font-semibold font-mono tracking-wide">
              <span className="h-2.5 w-2.5 rounded-full bg-gray-400"></span>
              ⚠️ Monitoring Status Unavailable
            </div>
          )}

          {monitoringStatus.state === 'loading' && (
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-gray-50 border border-gray-200 text-gray-500 text-xs font-semibold font-mono">
              <span className="h-2.5 w-2.5 rounded-full bg-gray-300 animate-pulse"></span>
              Checking status...
            </div>
          )}
        </div>

        {/* Right Side: Date, Live Clock, Alerts & Admin Badge */}
        <div className="flex flex-wrap items-center gap-4 text-xs sm:text-sm">
          {/* Live Date & Time */}
          <div className="flex flex-col text-right font-mono bg-forest-bg px-3 py-1.5 rounded-xl border border-forest-border/80">
            <span className="font-bold text-forest-text text-sm">{timeStr}</span>
            <span className="text-[11px] text-forest-muted font-medium">{dateStr}</span>
          </div>

          {/* Incident Indicator Badge — live count of real active incidents */}
          {activeIncidentCount !== null ? (
            <div
              className={`relative flex items-center gap-1.5 px-3 py-1.5 rounded-xl border font-mono text-xs font-semibold ${
                activeIncidentCount > 0
                  ? 'bg-amber-50 border-amber-300 text-amber-800'
                  : 'bg-forest-soft/40 border-forest-border text-forest-text'
              }`}
              title={`${activeIncidentCount} active incident${activeIncidentCount === 1 ? '' : 's'}`}
            >
              <span className={`h-2 w-2 rounded-full ${activeIncidentCount > 0 ? 'bg-amber-500 animate-pulse' : 'bg-emerald-500'}`} />
              {activeIncidentCount > 0 ? 'INCIDENT' : 'NO INCIDENTS'}
            </div>
          ) : (
            <div className="relative flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-gray-300 bg-gray-100 font-mono text-xs font-semibold text-gray-500">
              <span className="h-2 w-2 rounded-full bg-gray-400" />
              INCIDENT DATA UNAVAILABLE
            </div>
          )}

          {/* Alert Indicator Badge */}
          {alertCount !== null && (
            <div className="relative flex items-center justify-center p-2 rounded-xl bg-orange-50 border border-orange-200 text-orange-700" title={`${alertCount} Active Alerts`}>
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
              </svg>
              <span className="absolute -top-1 -right-1 bg-red-600 text-white font-bold text-[10px] w-4 h-4 rounded-full flex items-center justify-center">
                {alertCount}
              </span>
            </div>
          )}

          {/* Profile / Administrator Badge */}
          <div className="flex items-center gap-2 pl-2 border-l border-forest-border">
            <div className="w-8 h-8 rounded-full bg-forest-primary text-white font-bold flex items-center justify-center text-xs shadow-xs">
              HQ
            </div>
            <div className="hidden sm:block text-left">
              <p className="text-xs font-bold text-forest-text leading-none">Command Center</p>
              <p className="text-[10px] text-forest-muted font-medium leading-tight">Admin Level 1</p>
            </div>
          </div>

        </div>

      </div>
    </header>
  );
}

