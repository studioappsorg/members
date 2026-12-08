/** Settings: webhooks, and how long reports are kept. */

import { useState } from 'preact/hooks';
import { api, type Webhook } from '../api';
import { ask, FormBox } from '../box';
import { Button, Checkbox, CopyText, describe, Field, Loading, Notice, useLoad, useSubmit } from '../ui';

export function WebhooksCard() {
  const [result, reload] = useLoad(() => api<{ data: Webhook[]; events: string[] }>('/webhooks'));
  const [secret, setSecret] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const remove = async (w: Webhook) => { if (await ask('Remove this webhook?', 'Remove it', w.url)) { setError(null); api(`/webhooks/${w.id}`, 'DELETE').then(reload).catch((e) => setError(describe(e))); } };
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>Webhooks</h2><Button variant="primary" onClick={() => setAdding(true)}>Add a webhook</Button></div>
      <p class="muted small">Other apps hear what happens here. An accounting app that answers <code>sale.paid</code> with an <code>invoice_url</code> has it shown to the buyer as their tax invoice.</p>
      {secret && <Notice tone="success">Copy its signing secret now, it won't be shown again: <CopyText text={secret} /></Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && <>
        {result.data.data.length === 0 && <p class="muted">None yet.</p>}
        <ul class="plain-list">{result.data.data.map((w) => (
          <li key={w.id}><span class="step-words"><strong class="one-line">{w.url}</strong><div class="muted small">{w.events.includes('*') ? 'Everything' : w.events.join(', ')}{w.last?.status === 'failed' && ` · Not getting through: ${w.last.last_error}`}</div></span>
            <Button variant="danger" onClick={() => void remove(w)}>Remove</Button></li>
        ))}</ul>
        {adding && <Add events={result.data.events} onClose={() => setAdding(false)} onAdded={(s) => { setAdding(false); setSecret(s); reload(); }} />}
      </>}</Loading>
    </section>
  );
}

function Add({ events, onAdded, onClose }: { events: string[]; onAdded: (secret: string) => void; onClose: () => void }) {
  const [url, setUrl] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const { busy, error, onSubmit } = useSubmit(async () => {
    onAdded((await api<Webhook>('/webhooks', 'POST', { url, events: chosen.length ? chosen : ['*'] })).secret ?? '');
  });
  return (
    <FormBox title="Add a webhook" action="Add" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="Address" type="url" value={url} onValue={setUrl} required placeholder="https://…" />
      <details><summary>Only some events</summary>{events.map((e) => <Checkbox key={e} label={e} checked={chosen.includes(e)} onChecked={(on) => setChosen(on ? [...chosen, e] : chosen.filter((x) => x !== e))} />)}</details>
    </FormBox>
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
