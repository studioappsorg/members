/** Settings: the member area's look, links and address. */

import { useState } from 'preact/hooks';
import { api, type PortalSettings } from '../api';
import { Button, CopyText, Field, Loading, Notice, useLoad, useSubmit } from '../ui';

export function PortalCard() {
  const [result] = useLoad(() => api<PortalSettings>('/settings/portal'));
  return <Loading result={result}>{() => result.state === 'ready' && <Form initial={result.data} />}</Loading>;
}

function Form({ initial }: { initial: PortalSettings }) {
  const { url, ...rest } = initial;
  const [v, setV] = useState(rest);
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/portal', 'PUT', v); setSaved(true); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Member area</h2>
      <p class="muted small">Where your members sign in: <CopyText text={`${url}/`} /></p>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <div class="form-grid">
        <Field label="Logo address" type="url" value={v.logo_url} onValue={(logo_url) => set({ logo_url })} placeholder="https://…" hint="A picture on your website. Blank shows your business name." />
        <label class="field"><span>Colour</span><input type="color" value={v.accent} onInput={(e) => set({ accent: e.currentTarget.value })} /></label>
        <Field label="Contact email" type="email" value={v.support_email} onValue={(support_email) => set({ support_email })} />
        <Field label="Help page" type="url" value={v.help_url} onValue={(help_url) => set({ help_url })} />
        <Field label="Terms page" type="url" value={v.terms_url} onValue={(terms_url) => set({ terms_url })} />
      </div>
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}
