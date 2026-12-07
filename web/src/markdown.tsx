/** A Markdown field: the writing editor, or a plain box if it can't load. */

import { useEffect, useState } from 'preact/hooks';
import { api, type PortalSettings } from './api';
import { TextArea } from './ui';

export function MarkdownField({ label, value, onValue }: { label: string; value: string; onValue: (v: string) => void }) {
  const [mod, setMod] = useState<typeof import('./Writer') | null>(null);
  const [portal, setPortal] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    Promise.all([import('./Writer'), api<PortalSettings>('/settings/portal')])
      .then(([m, p]) => { setPortal(new URL(p.url, location.href).pathname); setMod(m); }, () => setFailed(true));
  }, []);
  if (failed) return <TextArea label={label} rows={14} value={value} onValue={onValue} hint="Markdown works." />;
  return <div class="field"><span>{label}</span>{mod ? <mod.Writer value={value} onValue={onValue} label={label} portal={portal} /> : <p class="muted">Loading the editor…</p>}</div>;
}

/** The editor reports typing a moment after it happens; a form waits for it before saving. */
export const settled = () => new Promise<void>((done) => { setTimeout(done, 350); });
