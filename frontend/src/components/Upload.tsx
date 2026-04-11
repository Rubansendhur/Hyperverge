import { useState } from 'react';

export default function Upload() {
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>([]);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setFile(e.dataTransfer.files[0]);
    }
  };

  const handleUpload = async () => {
    if (!file) return;
    setUploading(true);
    setError(null);
    setResult(null);
    setLogs([]);

    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await fetch('http://localhost:8000/api/upload_stream', {
        method: 'POST',
        body: formData,
      });
      
      const reader = res.body?.getReader();
      const decoder = new TextDecoder();

      if (!reader) throw new Error("No reader available");

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        
        const chunk = decoder.decode(value);
        const lines = chunk.split('\n');
        for (const line of lines) {
            if (line.startsWith('data: ')) {
                const dataStr = line.substring(6);
                try {
                    const data = JSON.parse(dataStr);
                    if (data.type === 'log') {
                        setLogs(prev => [...prev, data.data]);
                    } else if (data.type === 'result') {
                        setResult(data.data);
                    } else if (data.type === 'error') {
                        setError(data.data);
                    }
                } catch(e) {}
            }
        }
      }
    } catch (e: any) {
      setError(e.message);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div>
      <h1>Process Contract</h1>
      <p style={{ color: 'var(--text-muted)', marginBottom: '32px' }}>
        Drop a PDF to instantly extract dynamic schema mapped fields.
      </p>

      <div style={{ display: 'flex', gap: '32px' }}>
        <div style={{ flex: 1 }}>
          <div 
            className="glass-panel"
            style={{ 
              border: `2px dashed ${file ? 'var(--accent-cyan)' : 'var(--border-glow)'}`,
              padding: '64px 24px',
              textAlign: 'center',
              cursor: 'pointer',
              background: file ? 'rgba(0, 240, 255, 0.05)' : 'var(--bg-panel)',
            }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleDrop}
            onClick={() => document.getElementById('file-upload')?.click()}
          >
            <input 
              type="file" 
              id="file-upload" 
              style={{ display: 'none' }} 
              accept=".pdf"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
            {file ? (
              <h3 style={{ color: 'var(--accent-cyan)' }}>{file.name}</h3>
            ) : (
              <div>
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="var(--accent-purple)" strokeWidth="1" strokeLinecap="round" strokeLinejoin="round" style={{ marginBottom: '16px' }}>
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
                  <polyline points="17 8 12 3 7 8"></polyline>
                  <line x1="12" y1="3" x2="12" y2="15"></line>
                </svg>
                <h3>Drag & Drop PDF here</h3>
                <p style={{ color: 'var(--text-muted)', marginTop: '8px' }}>or click to browse</p>
              </div>
            )}
          </div>

          <button 
            className="button-primary" 
            style={{ width: '100%', marginTop: '24px', opacity: !file || uploading ? 0.5 : 1 }}
            disabled={!file || uploading}
            onClick={handleUpload}
          >
            {uploading ? 'Processing Architecture...' : 'Extract Fields'}
          </button>
          
          {error && <p style={{ color: '#ff4d4d', marginTop: '16px', background: 'rgba(255,77,77,0.1)', padding: '12px', borderRadius: '8px' }}>{error}</p>}
        </div>

        <div style={{ flex: 1.5, display: 'flex', flexDirection: 'column', gap: '24px' }}>
          {/* Agent Terminal */}
          {(uploading || logs.length > 0) && (
            <div className="glass-panel animate-fade-in" style={{ background: '#05080f', border: '1px solid rgba(0, 240, 255, 0.2)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '16px', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '12px' }}>
                <div style={{ width: 12, height: 12, borderRadius: '50%', background: '#ff5f56' }} />
                <div style={{ width: 12, height: 12, borderRadius: '50%', background: '#ffbd2e' }} />
                <div style={{ width: 12, height: 12, borderRadius: '50%', background: '#27c93f' }} />
                <span style={{ marginLeft: '12px', fontSize: '0.8rem', color: 'var(--accent-cyan)', fontFamily: 'monospace', letterSpacing: '1px' }}>AGENT_ORCHESTRATOR.EXE</span>
              </div>
              <div style={{ 
                fontFamily: 'monospace', 
                fontSize: '0.85rem', 
                color: '#e2e8f0', 
                maxHeight: '250px', 
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: '6px'
              }}>
                {logs.map((log, i) => (
                  <div key={i} className="animate-fade-in" style={{ display: 'flex', gap: '8px' }}>
                    <span style={{ color: 'var(--accent-purple)' }}>❯</span>
                    <span>{log}</span>
                  </div>
                ))}
                {uploading && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', opacity: 0.7, marginTop: '8px' }}>
                    <span style={{ color: 'var(--accent-purple)' }}>❯</span> 
                    <span style={{ animation: 'pulse 1.5s infinite' }}>Awaiting sub-agent sequence...</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {result && (
            <div className="glass-panel animate-fade-in" style={{ flex: 1, overflowY: 'auto' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
                <h3 style={{ color: 'var(--accent-cyan)' }}>Extraction Result</h3>
                <span style={{ fontSize: '0.8rem', background: 'rgba(123, 97, 255, 0.2)', color: 'var(--accent-purple)', padding: '4px 8px', borderRadius: '4px' }}>
                  {result.extracted_fields?.contract_type || 'Unknown Type'}
                </span>
              </div>
              <pre style={{ 
                fontFamily: 'monospace', 
                fontSize: '0.85rem', 
                background: 'rgba(0,0,0,0.3)', 
                padding: '16px', 
                borderRadius: '8px',
                overflowX: 'auto',
                color: '#e2e8f0'
              }}>
                {JSON.stringify(result.extracted_fields, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
