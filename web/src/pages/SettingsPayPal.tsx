/** Settings: taking payments through PayPal, for things paid for once. */

import { useState } from 'preact/hooks';
import { api, type PayPalInfo } from '../api';
import { ask } from '../box';
import { Button, describe, Field, formatDate, Loading, Notice, useLoad, useSubmit } from '../ui';

export function PayPalCard() {
  const [result, reload] = useLoad(() => api<PayPalInfo>('/settings/paypal'));
  return <Loading result={result}>{() => result.state === 'ready' && <Card s={result.data} reload={reload} />}</Loading>;
}

function Card({ s, reload }: { s: PayPalInfo; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const stop = async () => {
    if (!(await ask('Stop taking PayPal?', 'Stop taking it', 'People keep what they’ve bought. To refund a PayPal payment after this, do it in PayPal.'))) return;
    setError(null);
    api('/settings/paypal', 'DELETE').then(reload).catch((e) => setError(describe(e)));
  };
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>PayPal</h2>{s.connected && <Button variant="danger" onClick={() => void stop()}>Stop taking PayPal</Button>}</div>
      {error && <Notice tone="error">{error}</Notice>}
      {s.connected ? <p>Connected to PayPal. {s.test_mode && <span class="badge badge--amber">Test mode</span>}</p>
        : <p class="muted">Let people pay with PayPal as well as, or instead of, a card. The money goes straight to your own PayPal account.</p>}
      {s.connected && s.test_mode && <Notice>Nobody is really charged in test mode, but they do get what they buy. When it all works, connect your live Client ID and Secret.</Notice>}
      {s.connected && (s.webhook_set
        ? <p class="muted small">{s.heard_at ? `PayPal last reported something ${formatDate(s.heard_at)}.` : 'PayPal hasn’t reported anything yet. It will with your first sale.'}</p>
        : <p class="muted small">PayPal can only report to a secure address (https), so refunds you make in PayPal won’t show here. Refund from here instead, or connect again once you have one.</p>)}
      <p class="muted small">For things paid for once. Subscriptions and payment plans are paid by card, through Stripe.</p>
      <Keys s={s} reload={reload} />
    </section>
  );
}

function Keys({ s, reload }: { s: PayPalInfo; reload: () => void }) {
  const [id, setId] = useState('');
  const [secret, setSecret] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api('/settings/paypal/connect', 'POST', { client_id: id.trim(), secret: secret.trim() });
    setId(''); setSecret('');
    reload();
  });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="form-grid">
        <Field label={s.connected ? 'New Client ID' : 'Client ID'} value={id} onValue={setId} autoComplete="off" placeholder={s.connected ? `${s.client_id.slice(0, 10)}…` : ''} />
        <Field label={s.connected ? 'New Secret' : 'Secret'} type="password" value={secret} onValue={setSecret} autoComplete="new-password" />
      </div>
      <details class="guide"><summary>Where to find them</summary><ol>
        <li>You need a PayPal Business account. Sign in with it at <a href="https://developer.paypal.com/dashboard/applications" target="_blank" rel="noopener">developer.paypal.com</a>.</li>
        <li>Under Apps &amp; Credentials, choose Sandbox to try it out, or Live to take real money.</li>
        <li>Press Create App, name it Members, then copy its Client ID and Secret here.</li>
      </ol></details>
      <div><Button type="submit" variant={s.connected ? 'plain' : 'primary'} busy={busy} disabled={!id || !secret}>Connect</Button></div>
    </form>
  );
}
