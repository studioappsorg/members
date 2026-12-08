/** Settings: the member area's look, links and address. */

import { useState } from 'preact/hooks';
import { api, type PortalSettings } from '../api';
import { moved, Order } from '../lists';
import { Button, CopyText, Field, Loading, Notice, TextArea, useLoad, useSubmit } from '../ui';

const SECTIONS: Record<string, string> = {
  sessions: 'Next session', courses: 'My courses', groups: 'My groups (once Groups is here)', announcements: 'Announcements',
  timetable: 'Coming up', library: 'My library', account: 'My memberships',
};

export function PortalCard({ part }: { part: 'look' | 'dashboard' }) {
  const [result] = useLoad(() => api<PortalSettings>('/settings/portal'));
  return <Loading result={result}>{() => result.state === 'ready' && <Form initial={result.data} part={part} />}</Loading>;
}

/** As saved. The two parts are saved together, so each changes only its own. */
async function now(): Promise<Omit<PortalSettings, 'url'>> {
  const { url, ...rest } = await api<PortalSettings>('/settings/portal');
  return rest;
}

function Form({ initial, part }: { initial: PortalSettings; part: 'look' | 'dashboard' }) {
  const { url, ...rest } = initial;
  const [v, setV] = useState(rest);
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/settings/portal', 'PUT', part === 'look' ? { ...v, sections: (await now()).sections } : { ...(await now()), sections: v.sections }); setSaved(true); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>{part === 'look' ? 'Look and links' : "What's on the dashboard"}</h2>
      {part === 'look' && <p class="muted small">Where your members sign in: <CopyText text={`${url}/`} /></p>}
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      {part === 'look' && <><div class="form-grid">
        <Field label="Logo address" type="url" value={v.logo_url} onValue={(logo_url) => set({ logo_url })} placeholder="https://…" hint="A picture on your website. Blank shows your business name." />
        <label class="field"><span>Colour</span><input type="color" value={v.accent} onInput={(e) => set({ accent: e.currentTarget.value })} /></label>
        <Field label="Contact email" type="email" value={v.support_email} onValue={(support_email) => set({ support_email })} />
        <Field label="Help page" type="url" value={v.help_url} onValue={(help_url) => set({ help_url })} />
        <Field label="Terms page" type="url" value={v.terms_url} onValue={(terms_url) => set({ terms_url })} />
      </div>
      <TextArea label="Welcome" value={v.welcome} onValue={(welcome) => set({ welcome })} hint="Shown at the top of each member's dashboard. Markdown works." /></>}
      {part === 'dashboard' && <div class="field portal-parts"><ul class="plain-list">
        {v.sections.map((key, n) => <li key={key}><span>{SECTIONS[key] ?? key}</span><span class="row-actions"><Order n={n} of={v.sections.length} name={SECTIONS[key] ?? key} move={(by) => set({ sections: moved(v.sections, n, by) })} /><button type="button" class="icon-btn" aria-label={`Hide ${SECTIONS[key]}`} onClick={() => set({ sections: v.sections.filter((x) => x !== key) })}>×</button></span></li>)}
      </ul>
        {Object.keys(SECTIONS).some((k) => !v.sections.includes(k)) && <span class="row-actions">{Object.keys(SECTIONS).filter((k) => !v.sections.includes(k)).map((k) => <Button key={k} onClick={() => set({ sections: [...v.sections, k] })}>Show {SECTIONS[k]}</Button>)}</span>}
        <small class="muted">Sections only show to members they apply to.</small></div>}
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}
