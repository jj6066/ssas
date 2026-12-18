import React, { useRef, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { control } from './Shared';
import { fetchToolkit } from '@/lib/sumoToolkitDownload';

const metadata = import.meta.glob('/src/assets/sumo-toolkit/toolkit.json', { eager: true, import: 'default' });
const files = import.meta.glob('/src/assets/sumo-toolkit/*.zip', { eager: true, query: '?url&no-inline', import: 'default' });
/** @type {{version: string, filename: string, size_bytes: number, sha256: string} | undefined} */
const meta = /** @type {{version: string, filename: string, size_bytes: number, sha256: string} | undefined} */ (metadata['/src/assets/sumo-toolkit/toolkit.json']);
const toolkit = meta && files[`/src/assets/sumo-toolkit/${meta.filename}`] ? { ...meta, url: files[`/src/assets/sumo-toolkit/${meta.filename}`] } : null;

export default function ToolkitDownload() {
  const pending = useRef(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  if (!toolkit) return null;
  const download = async () => {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError('');
    try {
      const blob = await fetchToolkit(toolkit);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href = url; a.download = toolkit.filename;
      document.body.appendChild(a); a.click(); a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setError('工具包暫時無法下載，請稍後再試。');
    } finally { pending.current = false; setBusy(false); }
  };
  return <div className="min-w-0">
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={`${control} inline-flex h-8 items-center gap-2`} disabled={busy} aria-busy={busy} onClick={download}>
        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
        {busy ? '下載中…' : '下載實驗工具包'}
      </button><span className="text-xs text-muted-foreground">v{toolkit.version}</span>
    </div>
    {error && <p role="status" className="mt-2 text-xs text-destructive">{error}</p>}
  </div>;
}
