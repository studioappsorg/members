/** Settings: what certificates look like. */

import { useState } from 'preact/hooks';
import { api, apiUrl, type CertTemplate } from '../api';
import { Button, describe, Field, Loading, Notice, useLoad, useSubmit } from '../ui';
import { uploadFile } from '../upload';

export function CertificateCard() {
  const [result] = useLoad(() => api<CertTemplate>('/settings/certificate'));
  return <Loading result={result}>{() => result.state === 'ready' && <Form initial={result.data} />}</Loading>;
}

function Form({ initial }: { initial: CertTemplate }) {
  const [v, setV] = useState(initial);
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const set = (patch: Partial<CertTemplate>) => { setV({ ...v, ...patch }); setMessage(null); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/certificate', 'PUT', v); setMessage({ tone: 'success', text: 'Saved.' }); });
  const picture = (key: 'logo_file' | 'signature_file', label: string) => (
    <label class="field"><span>{label}</span><input type="file" accept="image/png,image/jpeg" onChange={(e) => { const f = e.currentTarget.files?.[0]; if (f) uploadFile(f, { picture: true }).then((x) => set({ [key]: x.id })).catch((x) => setMessage({ tone: 'error', text: describe(x) })); }} />
      {v[key] && <small class="muted">Added. <button type="button" class="link-btn" onClick={() => set({ [key]: '' })}>Remove</button></small>}</label>
  );
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Certificates</h2>
      <p class="muted small">Switch certificates on for each course. They use your colour from Member area.</p>
      {error && <Notice tone="error">{error}</Notice>}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div class="form-grid">
        <Field label="Heading" value={v.heading} onValue={(heading) => set({ heading })} />
        <Field label="Between the name and the course" value={v.wording} onValue={(wording) => set({ wording })} />
        <Field label="Signed by" value={v.signer} onValue={(signer) => set({ signer })} />
        {picture('signature_file', 'Signature picture')}
        {picture('logo_file', 'Logo')}
      </div>
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Save</Button><a class="btn" href={apiUrl('/settings/certificate/sample')} target="_blank" rel="noopener">See a sample</a></div>
    </form>
  );
}
