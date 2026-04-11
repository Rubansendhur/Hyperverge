import { useState } from 'react';
import './index.css';
import Dashboard from './components/Dashboard';
import Upload from './components/Upload';
import Query from './components/Query';

function App() {
  const [activeTab, setActiveTab] = useState('dashboard');

  return (
    <div style={{ display: 'flex', minHeight: '100vh', gap: '24px' }}>
      <aside className="glass-panel" style={{ width: '250px', margin: '24px 0 24px 24px', display: 'flex', flexDirection: 'column', gap: '16px', position: 'sticky', top: '24px', height: 'calc(100vh - 48px)' }}>
        <h2 style={{ color: 'var(--accent-cyan)', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"></path><polyline points="3.27 6.96 12 12.01 20.73 6.96"></polyline><line x1="12" y1="22.08" x2="12" y2="12"></line></svg>
          LegalLens
        </h2>
        <nav style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '32px' }}>
          {['dashboard', 'upload', 'query'].map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              style={{
                background: activeTab === tab ? 'rgba(123, 97, 255, 0.2)' : 'transparent',
                border: `1px solid ${activeTab === tab ? 'var(--accent-purple)' : 'transparent'}`,
                color: activeTab === tab ? 'white' : 'var(--text-muted)',
                padding: '12px 16px',
                borderRadius: '8px',
                textAlign: 'left',
                cursor: 'pointer',
                fontFamily: "'Outfit', sans-serif",
                textTransform: 'capitalize',
                fontWeight: 500,
                transition: 'all 0.2s',
                display: 'flex',
                alignItems: 'center',
                gap: '12px'
              }}
            >
              {tab === 'dashboard' && <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="3" width="7" height="9"></rect><rect x="14" y="3" width="7" height="5"></rect><rect x="14" y="12" width="7" height="9"></rect><rect x="3" y="16" width="7" height="5"></rect></svg>}
              {tab === 'upload' && <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>}
              {tab === 'query' && <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>}
              {tab}
            </button>
          ))}
        </nav>
      </aside>

      <main style={{ flex: 1, padding: '24px 48px 24px 0' }}>
        <div className="animate-fade-in" key={activeTab}>
          {activeTab === 'dashboard' && <Dashboard />}
          {activeTab === 'upload' && <Upload />}
          {activeTab === 'query' && <Query />}
        </div>
      </main>
    </div>
  );
}

export default App;
