import { useState, useEffect } from 'react';

export default function Dashboard() {
  const [stats, setStats] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch('http://localhost:8000/api/portfolio')
      .then(res => res.json())
      .then(data => {
        setStats(data);
        setLoading(false);
      })
      .catch(e => {
        console.error(e);
        setLoading(false);
      });
  }, []);

  return (
    <div>
      <h1>Portfolio Overview</h1>
      <p style={{ color: 'var(--text-muted)', marginBottom: '32px' }}>
        High-level legal operations mapped to enterprise systems.
      </p>

      {loading ? (
        <div style={{ display: 'flex', gap: '24px' }}>
          {[1,2,3].map(i => (
            <div key={i} className="glass-panel" style={{ flex: 1, height: '140px', animation: 'pulse 1.5s infinite' }}></div>
          ))}
        </div>
      ) : stats ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
          
          <div style={{ display: 'flex', gap: '24px' }}>
            <div className="glass-panel" style={{ flex: 1 }}>
              <h3 style={{ color: 'var(--text-muted)', marginBottom: '8px', fontSize: '0.9rem', textTransform: 'uppercase' }}>Database Integration</h3>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <div style={{ width: 12, height: 12, borderRadius: '50%', background: stats.databricks_active ? '#00E676' : '#FF3D00' }}></div>
                <h2 style={{ fontSize: '1.5rem', fontWeight: 500 }}>
                  {stats.databricks_active ? 'Databricks Unity Catalog' : 'Local JSON Storage'}
                </h2>
              </div>
            </div>
            
            <div className="glass-panel" style={{ flex: 1 }}>
              <h3 style={{ color: 'var(--text-muted)', marginBottom: '8px', fontSize: '0.9rem', textTransform: 'uppercase' }}>Total Contracts</h3>
              <h2 style={{ fontSize: '2.5rem', color: 'var(--accent-cyan)' }}>
                {stats.databricks_active ? stats.databricks_contracts_count : stats.local_contracts_count}
              </h2>
            </div>
          </div>

          <div className="glass-panel">
            <h3 style={{ marginBottom: '24px' }}>Risk Analysis Breakdown</h3>
            <div style={{ display: 'flex', gap: '16px' }}>
              {Object.entries(stats.risk_breakdown || {}).map(([level, count]) => (
                <div key={level} style={{ flex: 1, background: 'rgba(255,255,255,0.03)', padding: '16px', borderRadius: '12px', textAlign: 'center', border: '1px solid rgba(255,255,255,0.05)' }}>
                  <h4 style={{ color: level === 'HIGH' ? '#ff4d4d' : level === 'MEDIUM' ? '#ffb84d' : '#4dff4d', marginBottom: '8px' }}>{level}</h4>
                  <h2 style={{ fontSize: '2rem' }}>{count as number}</h2>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div className="glass-panel">
          <p>Failed to load statistics. Ensure the backend is running.</p>
        </div>
      )}
    </div>
  );
}
