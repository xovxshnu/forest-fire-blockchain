import { useState, useEffect } from 'react';
import { getBlockchainRecords, getBlockchainVerification } from '../services/api';
import TamperPanel from '../demo/TamperPanel';

const DEMO = import.meta.env.VITE_DEMO === '1';

const HashDisplay = ({ label, hash }) => {
  if (!hash) return null;
  const shortHash = `${hash.substring(0, 8)}...${hash.substring(hash.length - 8)}`;
  return (
    <div className="flex justify-between items-center bg-panel2 p-2 rounded text-xs font-mono">
      <span className="text-ash">{label}:</span>
      <button 
        onClick={() => navigator.clipboard.writeText(hash)}
        className="text-ink hover:text-risk-moderate transition"
        title="Copy full hash"
      >
        {shortHash} 📋
      </button>
    </div>
  );
};

export default function BlockchainRecords() {
  const [records, setRecords] = useState([]);
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const fetchData = async () => {
      try {
        const [recData, statusData] = await Promise.all([
          getBlockchainRecords(),
          getBlockchainVerification()
        ]);
        setRecords(recData);
        setStatus(statusData);
      } catch (error) {
        console.error("Error loading blockchain data", error);
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [revision]);

  const linkedChain = records.filter(r => r.index !== null).sort((a, b) => b.index - a.index);
  const legacyRecords = records.filter(r => r.index === null);

  if (loading) return <div className="cmd-card p-10 text-center text-forest-muted text-sm">Loading blockchain records…</div>;

  return (
    <div className="max-w-6xl mx-auto space-y-8">
      <header>
        <h1 className="text-3xl font-bold text-ink">Blockchain Audit Trail</h1>
        <p className="mt-1 text-ash">{DEMO ? 'AI prediction records, hash-linked and verified with SHA-256 in your browser.' : 'Immutable AI prediction records verified through local SHA-256 hashing and Ethereum Sepolia.'}</p>
      </header>
      
      {DEMO && <TamperPanel onChange={() => setRevision((r) => r + 1)} />}

      {/* Integrity Status */}
      <section className={`p-6 rounded-xl border ${status?.valid ? 'border-risk-low bg-risk-low/10' : 'border-risk-critical bg-risk-critical/10'}`}>
        <h2 className="text-sm font-bold text-ink mb-1 uppercase tracking-wider">System Integrity</h2>
        <p className={`text-2xl font-mono font-bold ${status?.valid ? 'text-risk-low' : 'text-risk-critical'}`}>
          {status?.valid ? '● CHAIN VERIFIED' : '● TAMPERING DETECTED'}
        </p>
        <p className="text-sm mt-2 text-ash">{status?.valid ? 'All linked blocks passed SHA-256 and previous-hash validation.' : `Invalid Block #${status?.invalid_block}: ${status?.reason}`}</p>
      </section>

      {/* Linked Chain */}
      <section>
        <h2 className="text-lg font-bold text-ink mb-6">Chain Audit Trail</h2>
        <div className="space-y-6">
          {linkedChain.map((block, i) => (
            <div key={block.id} className="relative">
              {/* Connector */}
              {i < linkedChain.length - 1 && (
                <div className="absolute left-8 top-16 h-8 w-0.5 bg-line"></div>
              )}
              
              <div className="ml-0 md:ml-16 p-6 rounded-xl border border-line bg-panel shadow-sm">
                <div className="flex justify-between items-start mb-6">
                  <div>
                    <h3 className="text-xl font-bold text-ink">BLOCK #{block.index}</h3>
                    <p className="text-xs text-ash font-mono uppercase">{block.eventType} • {block.timestamp}</p>
                  </div>
                  {block.riskLevel && (
                    <span className={`px-3 py-1 rounded-full text-xs font-bold uppercase ${
                      block.riskLevel === 'CRITICAL' ? 'bg-risk-critical/20 text-risk-critical' : 
                      block.riskLevel === 'HIGH' ? 'bg-risk-high/20 text-risk-high' : 'bg-risk-moderate/20 text-risk-moderate'
                    }`}>
                      {block.riskLevel} Risk
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <HashDisplay label="Prev" hash={block.previousHash} />
                    <HashDisplay label="Curr" hash={block.currentHash} />
                  </div>
                  <div className="text-sm space-y-1 text-ink">
                    <p><span className="text-ash">Zone:</span> {block.zoneName || 'N/A'}</p>
                    <p><span className="text-ash">Probability:</span> {block.fireProbability ? `${(block.fireProbability * 100).toFixed(1)}%` : 'N/A'}</p>
                  </div>
                </div>

                {/* Ethereum Panel */}
                {block.ethereumStatus ? (
                  <div className="mt-6 p-4 rounded-lg border border-line bg-panel2">
                    <div className="flex justify-between items-center mb-3">
                      <h4 className="text-sm font-bold text-ink uppercase tracking-wider">Ethereum Sepolia</h4>
                      <span className={`px-2 py-1 rounded text-[10px] font-bold uppercase ${block.ethereumStatus === 'CONFIRMED' ? 'bg-risk-low/20 text-risk-low' : 'bg-risk-critical/20 text-risk-critical'}`}>
                        {block.ethereumStatus}
                      </span>
                    </div>
                    
                    {block.ethereumStatus === 'CONFIRMED' ? (
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs text-ink font-mono">
                        <div><span className="text-ash">Block:</span> {block.ethereumBlockNumber}</div>
                        <div><span className="text-ash">Chain:</span> {block.ethereumChainId}</div>
                        <div className="col-span-2 text-right">
                          <a href={`https://sepolia.etherscan.io/tx/${block.ethereumTxHash}`} target="_blank" rel="noopener noreferrer" className="text-risk-moderate hover:underline">
                            View Transaction ↗
                          </a>
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-risk-critical font-mono">Error: {block.ethereumErrorMessage}</p>
                    )}
                  </div>
                ) : (
                  <div className="mt-6 p-4 rounded-lg border border-line bg-panel2 text-xs text-ash">
                    {DEMO ? 'Ethereum Sepolia: not available in the demo' : 'Ethereum metadata unavailable'}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Legacy */}
      <section className="opacity-60">
        <h2 className="text-lg font-bold text-ink mb-4">Legacy Records</h2>
        <div className="space-y-2">
          {legacyRecords.map(r => (
            <div key={r.id} className="p-4 bg-panel rounded border border-line text-sm flex justify-between items-center">
              <span className="text-ink">{r.action}</span>
              <span className="text-ash font-mono text-xs">{r.timestamp}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
