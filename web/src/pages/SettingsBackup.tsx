/** Settings: download a backup of this account, or put one back. */

import { useState } from 'preact/hooks';
import { apiUrl, uploadForm } from '../api';
import { ask } from '../box';
import { Button, Notice } from '../ui';

export function BackupCard() {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const restore = async () => {
    if (!file) return;
    if (!(await ask('Replace everything in this account?', 'Replace it all', `With “${file.name}”. What’s here now is saved on the server first.`))) return;
    setBusy(true);
    setMessage(null);
    try {
      const form = new FormData();
      form.append('file', file);
      const body = await uploadForm<{ saved_as: string }>('/restore', form);
      setMessage({ tone: 'success', text: `Restored. What was here before is saved on the server as ${body.saved_as}. Reloading…` });
      setTimeout(() => location.reload(), 1500);
    } catch (e) {
      setMessage({ tone: 'error', text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <section class="card form-card">
      <h2>Backups</h2>
      <p class="muted small">A backup holds everything in this account: products, members, access, content and settings. Keep one somewhere safe now and then. (Whoever runs the server can back up every account with <code>members backup</code>.)</p>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div><a class="btn" href={apiUrl('/backup')} download>Download a backup</a></div>
      <label class="field"><span>Restore from a backup</span>
        <input type="file" accept=".gz,.tar.gz,application/gzip" onChange={(e) => setFile(e.currentTarget.files?.[0] ?? null)} /></label>
      <div><Button variant="danger" disabled={!file} busy={busy} onClick={() => void restore()}>Restore</Button></div>
    </section>
  );
}
