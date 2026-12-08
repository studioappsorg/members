/** Settings: taking payments, through Stripe. */

import { useState } from 'preact/hooks';
import { api, type StripeInfo } from '../api';
import { Button, Checkbox, CopyText, Field, formatDate, Loading, Notice, useLoad, useSubmit } from '../ui';

export function StripeCard() {
  const [result, reload] = useLoad(() => api<StripeInfo>('/settings/stripe'));
  return <Loading result={result}>{() => result.state === 'ready' && <Card s={result.data} reload={reload} />}</Loading>;
}

function Card({ s, reload }: { s: StripeInfo; reload: () => void }) {
  return (
    <section class="card form-card">
      <h2>Cards</h2>
      {s.connected ? (
        <p>Connected to Stripe{s.business && <> as <strong>{s.business}</strong></>}. {s.test_mode && <span class="badge badge--amber">Test mode</span>}</p>
      ) : <p class="muted">Connect Stripe to take cards. Payments go straight to your own Stripe account.</p>}
      {s.connected && (s.webhook_set ? (
        <p class="muted small">{s.heard_at ? `Stripe last reported something ${formatDate(s.heard_at)}.` : "Stripe hasn't reported anything yet. It will with your first sale."}</p>
      ) : <Webhook s={s} reload={reload} />)}
      {s.hosted ? <Onboard s={s} /> : <Key s={s} reload={reload} />}
      {s.connected && <Options s={s} />}
    </section>
  );
}

/** On the hosted service: the business's own Stripe account, with no keys to paste. */
function Onboard({ s }: { s: StripeInfo }) {
  const { busy, error, onSubmit } = useSubmit(async () => { const { url } = await api<{ url: string }>('/settings/stripe/onboard', 'POST'); (window.top ?? window).location.href = url; });
  if (s.can_charge) return null;
  return <form class="form" onSubmit={onSubmit}>{error && <Notice tone="error">{error}</Notice>}{s.connected && <Notice>Stripe needs a little more from you before you can sell.</Notice>}<div><Button type="submit" variant="primary" busy={busy}>{s.connected ? 'Finish connecting Stripe' : 'Connect Stripe'}</Button></div></form>;
}

function Key({ s, reload }: { s: StripeInfo; reload: () => void }) {
  const [key, setKey] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/stripe/connect', 'POST', { secret_key: key.trim() }); setKey(''); reload(); });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label={s.connected ? 'Change the secret key' : 'Secret key'} type="password" value={key} onValue={setKey} autoComplete="off" placeholder="sk_live_…"
             hint="In Stripe: Developers > API keys. Start with a test key (sk_test_…) to try it out." />
      <div><Button type="submit" variant={s.connected ? 'plain' : 'primary'} busy={busy} disabled={!key}>Connect</Button></div>
    </form>
  );
}

function Webhook({ s, reload }: { s: StripeInfo; reload: () => void }) {
  const [secret, setSecret] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/stripe', 'PATCH', { webhook_secret: secret.trim() }); reload(); });
  return (
    <form class="inset" onSubmit={onSubmit}>
      <Notice tone="error">One more step: Stripe doesn't know where to report sales, so nothing can be sold yet.</Notice>
      <ol>
        <li>In Stripe, open Developers &gt; Webhooks and add an endpoint with this address: <CopyText text={s.webhook_url} /></li>
        <li>Choose API version <code>{s.version}</code> and these events: <span class="small">{s.events.join(', ')}</span></li>
        <li>Copy its signing secret here.</li>
      </ol>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label="Signing secret" type="password" value={secret} onValue={setSecret} placeholder="whsec_…" />
      <div><Button type="submit" variant="primary" busy={busy} disabled={!secret}>Save</Button></div>
    </form>
  );
}

function Options({ s }: { s: StripeInfo }) {
  const [grace, setGrace] = useState(String(s.grace_days));
  const [terms, setTerms] = useState(s.ask_terms);
  const [saved, setSaved] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/stripe', 'PATCH', { grace_days: Number(grace), ask_terms: terms }); setSaved(true); });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <Field label="Days of grace after a failed payment" type="number" value={grace} onValue={(v) => { setGrace(v); setSaved(false); }} />
      <Checkbox label="Buyers must agree to your terms" checked={terms} onChecked={(v) => { setTerms(v); setSaved(false); }} hint="Add your terms page in Stripe first, under Settings > Public details. For PayPal, add it under Member area." />
      <div><Button type="submit" busy={busy}>Save</Button></div>
    </form>
  );
}
