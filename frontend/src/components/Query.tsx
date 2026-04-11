import { useState } from 'react';

export default function Query() {
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<{question: string, answer: string} | null>(null);

  const handleQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    
    setLoading(true);
    try {
      const res = await fetch('http://localhost:8000/api/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: query })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Query failed');
      setResponse({ question: query, answer: data.answer });
      setQuery('');
    } catch (e: any) {
      alert(e.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ height: 'calc(100vh - 100px)', display: 'flex', flexDirection: 'column' }}>
      <h1>Portfolio Intelligence</h1>
      <p style={{ color: 'var(--text-muted)', marginBottom: '32px' }}>
        Chat with your entire contract portfolio using multi-document synthesis.
      </p>

      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '24px' }}>
        {response ? (
          <div className="glass-panel animate-fade-in" style={{ flex: 1, overflowY: 'auto' }}>
            <div style={{ marginBottom: '24px' }}>
              <div style={{ color: 'var(--text-muted)', fontSize: '0.9rem', marginBottom: '8px' }}>You asked:</div>
              <div style={{ background: 'rgba(255,255,255,0.05)', padding: '16px', borderRadius: '8px', borderLeft: '4px solid var(--accent-purple)' }}>
                {response.question}
              </div>
            </div>
            <div>
              <div style={{ color: 'var(--accent-cyan)', fontSize: '0.9rem', marginBottom: '8px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"></path></svg>
                LegalLens Agent:
              </div>
              <div style={{ lineHeight: '1.6', whiteSpace: 'pre-wrap' }}>
                {response.answer}
              </div>
            </div>
          </div>
        ) : (
          <div className="glass-panel" style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', color: 'var(--text-muted)' }}>
            <svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" style={{ marginBottom: '16px', opacity: 0.5 }}><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>
            <p>Ask a question across all processed contracts (e.g. "Which contracts have uncapped liability?")</p>
          </div>
        )}

        <form onSubmit={handleQuery} style={{ display: 'flex', gap: '16px' }}>
          <input 
            className="input-styled" 
            style={{ flex: 1 }} 
            placeholder="Query your legal portfolio..." 
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            disabled={loading}
          />
          <button type="submit" className="button-primary" disabled={loading || !query.trim()}>
            {loading ? 'Synthesizing...' : 'Submit'}
          </button>
        </form>
      </div>
    </div>
  );
}
