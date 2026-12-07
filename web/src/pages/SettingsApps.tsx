/** Settings: webhooks, and how long reports are kept. */

import { useState } from 'preact/hooks';
import { api, type Webhook } from '../api';
import { Button, Checkbox, CopyText, Field, Loading, Notice, useLoad, useSubmit } from '../ui';

export function WebhooksCard() {
  const [result, reload] = useLoad(() => api<{ data: Webhook[]; events: string[] }>('/webhooks'));
  const [secret, setSecret] = useState<string | null>(null);
  return (
    <section class="card form-card">
      <h2>Webhooks</h2>
      <p class="muted small">Other apps hear what happens here. An accounting app that answers <code>sale.paid</code> with an <code>invoice_url</code> has it shown to the buyer as their tax invoice.</p>
      {secret && <Notice tone="success">Copy its signing secret now, it won't be shown again: <CopyText text={secret} /></Notice>}
      <Loading result={result}>{() => result.state === 'ready' && <>
        <ul class="plain-list">{result.data.data.map((w) => (
          <li key={w.id}><span><strong>{w.url}</strong><div class="muted small">{w.events.includes('*') ? 'Everything' : w.events.join(', ')}{w.last?.status === 'failed' && ` · Not getting through: ${w.last.last_error}`}</div></span>
            <Button variant="danger" onClick={() => { if (confirm('Remove this webhook?')) void api(`/webhooks/${w.id}`, 'DELETE').then(reload); }}>Remove</Button></li>
        ))}</ul>
        <Add events={result.data.events} onAdded={(s) => { setSecret(s); reload(); }} />
      </>}</Loading>
    </section>
  );
}

function Add({ events, onAdded }: { events: string[]; onAdded: (secret: string) => void }) {
  const [url, setUrl] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const { busy, error, onSubmit } = useSubmit(async () => {
    const made = await api<Webhook>('/webhooks', 'POST', { url, events: chosen.length ? chosen : ['*'] });
    setUrl(''); setChosen([]);
    onAdded(made.secret ?? '');
  });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label="Address" type="url" value={url} onValue={setUrl} required placeholder="https://…" />
      <details><summary>Only some events</summary>{events.map((e) => <Checkbox key={e} label={e} checked={chosen.includes(e)} onChecked={(on) => setChosen(on ? [...chosen, e] : chosen.filter((x) => x !== e))} />)}</details>
      <div><Button type="submit" busy={busy}>Add</Button></div>
    </form>
  );
}

export function ReportsCard() {
  const [result] = useLoad(() => api<{ months: number; secret: string }>('/settings/deliveries'));
  return <Loading result={result}>{() => result.state === 'ready' && <Keep initial={result.data} />}</Loading>;
}

function Keep({ initial }: { initial: { months: number; secret: string } }) {
  const [months, setMonths] = useState(String(initial.months));
  const [secret, setSecret] = useState(initial.secret);
  const [saved, setSaved] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async () => { const r = await api<{ secret: string }>('/settings/deliveries', 'PUT', { months: Number(months) }); setSecret(r.secret); setSaved(true); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Reports made to order</h2>
      <p class="muted small">Another app makes each one and delivers it here with an API key. Members are warned a month before their copy is deleted, and can ask for another.</p>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <Field label="Keep each copy for this many months" type="number" value={months} onValue={(v) => { setMonths(v); setSaved(false); }} hint="0 keeps them for good." />
      {secret && <p class="small">Orders sent to the app that makes them are signed with: <CopyText text={secret} /></p>}
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}
