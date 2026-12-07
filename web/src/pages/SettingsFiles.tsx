/** Settings: where files are kept (Cloudflare R2, or this server). */

import { useState } from 'preact/hooks';
import { api, type FileStorage } from '../api';
import { Button, CopyText, describe, Field, Loading, Notice, useLoad, useSubmit } from '../ui';

export function FilesCard() {
  const [result] = useLoad(() => api<FileStorage>('/settings/files'));
  return <Loading result={result}>{() => result.state === 'ready' && <Form initial={result.data} />}</Loading>;
}

function Form({ initial }: { initial: FileStorage }) {
  const [v, setV] = useState({ endpoint: initial.endpoint, bucket: initial.bucket, region: initial.region, access_key: initial.access_key });
  const [secret, setSecret] = useState('');
  const [state, setState] = useState(initial);
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const body = () => ({ ...v, ...(secret ? { secret_key: secret } : {}) });
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setMessage(null); };
  const { busy, error, onSubmit } = useSubmit(async () => {
    setState(await api<FileStorage>('/settings/files', 'PUT', body()));
    setSecret('');
    setMessage({ tone: 'success', text: 'Saved.' });
  });
  const test = () => {
    setMessage(null);
    api<{ ok: boolean; message: string }>('/settings/files/test', 'POST', body())
      .then((r) => setMessage({ tone: r.ok ? 'success' : 'error', text: r.message })).catch((e) => setMessage({ tone: 'error', text: describe(e) }));
  };
  const cors = JSON.stringify([{ AllowedOrigins: [location.origin], AllowedMethods: ['PUT', 'GET'], AllowedHeaders: ['*'], MaxAgeSeconds: 3600 }]);
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Files</h2>
      <p class="muted small">{state.configured ? 'Files are kept on the storage below.' : state.by_server ? 'Files are kept on storage the server provides.' : 'Files are kept on this server. For large files, Cloudflare R2 is better: downloads from it are free.'}</p>
      {error && <Notice tone="error">{error}</Notice>}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div class="form-grid">
        <Field label="Endpoint" value={v.endpoint} onValue={(endpoint) => set({ endpoint })} placeholder="https://….r2.cloudflarestorage.com" />
        <Field label="Bucket" value={v.bucket} onValue={(bucket) => set({ bucket })} />
        <Field label="Access key ID" value={v.access_key} onValue={(access_key) => set({ access_key })} autoComplete="off" />
        <Field label="Secret access key" type="password" value={secret} onValue={setSecret} autoComplete="new-password" hint={state.secret_set ? 'Saved. Type a new one to change it.' : ''} />
        <Field label="Region" value={v.region} onValue={(region) => set({ region })} hint="auto for R2." />
      </div>
      <details class="guide"><summary>Setting up Cloudflare R2</summary><ol>
        <li>In Cloudflare, open R2 and create a bucket. Leave it private.</li>
        <li>Under Manage API tokens, make a token with Object Read & Write for that bucket. Copy its keys and endpoint here.</li>
        <li>In the bucket's settings, set this CORS policy so this site can upload to it: <CopyText text={cors} /></li>
      </ol></details>
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Save</Button><Button onClick={test}>Test</Button></div>
    </form>
  );
}
