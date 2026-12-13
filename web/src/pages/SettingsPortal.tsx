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

interface MemberAddress {
  host: string;
  status: '' | 'waiting' | 'certificate' | 'live' | 'problem';
  detail: string;
  record: { type: string; name: string; value: string } | null;
  url: string;
  hub_url: string;
  can_choose: boolean;
}

const STATE: Record<string, string> = {
  waiting: 'Waiting for the DNS record',
  certificate: 'Getting a certificate. This usually takes a minute or two.',
  live: 'Live',
  problem: 'There is a problem',
};

/** Where the member area is: StudioHub's address, or a name of the business's own. */
export function AddressCard() {
  const [result, reload] = useLoad(() => api<MemberAddress>('/settings/address'));
  return <Loading result={result}>{() => result.state === 'ready' && <AddressForm initial={result.data} reload={reload} />}</Loading>;
}

function AddressForm({ initial, reload }: { initial: MemberAddress; reload: () => void }) {
  const [a, setA] = useState(initial);
  const [own, setOwn] = useState(Boolean(initial.host));
  const [host, setHost] = useState(initial.host);
  const save = useSubmit(async () => { setA(await api<MemberAddress>('/settings/address', 'PUT', { host })); });
  const check = useSubmit(async () => { setA(await api<MemberAddress>('/settings/address/check', 'POST')); });
  const drop = useSubmit(async () => { setA(await api<MemberAddress>('/settings/address', 'DELETE')); setOwn(false); setHost(''); reload(); });
  const error = save.error || check.error || drop.error;
  return (
    <div class="card form-card">
      <h2>Where the member area is</h2>
      <p class="muted small">Members go to <CopyText text={`${a.url}/`} /></p>
      {error && <Notice tone="error">{error}</Notice>}
      {!a.can_choose && <p class="muted">A name of your own for the member area comes with StudioHub.</p>}
      {a.can_choose && <>
        <label class="field radio-row"><input type="radio" name="where" checked={!own} onChange={() => setOwn(false)} /> <span>On your StudioHub address: <code>{a.hub_url}/</code></span></label>
        <label class="field radio-row"><input type="radio" name="where" checked={own} onChange={() => setOwn(true)} /> <span>On a name of its own, like <code>members.yourbusiness.com</code></span></label>
        {own && <form class="stack" onSubmit={save.onSubmit}>
          <Field label="Name" value={host} onValue={setHost} placeholder="members.yourbusiness.com" hint="A name on your own domain. The installed app on members' phones shows it." />
          <div><Button type="submit" variant="primary" busy={save.busy}>{a.host && a.host === host.trim().toLowerCase() ? 'Save' : 'Use this name'}</Button></div>
        </form>}
        {a.host && <>
          <Notice tone={a.status === 'live' ? 'success' : a.status === 'problem' ? 'error' : 'info'}>
            <strong>{a.host}</strong>: {STATE[a.status] ?? a.status}
            {a.status !== 'live' && a.detail && <div class="small">{a.detail}</div>}
            {a.status === 'waiting' && a.record && <p class="small">Add this record where your domain's DNS is kept: <strong>{a.record.type}</strong> · name <code>{a.record.name}</code> · value <code>{a.record.value}</code>. StudioHub checks every few minutes.</p>}
            {a.status === 'live' && <p class="small">Links in emails use it, and the old address sends people on to it.</p>}
          </Notice>
          <span class="row-actions">
            {a.status !== 'live' && <Button busy={check.busy} onClick={() => check.onSubmit(new Event("click"))}>Check now</Button>}
            {!own && <Button busy={drop.busy} onClick={() => drop.onSubmit(new Event("click"))}>Go back to the StudioHub address</Button>}
          </span>
        </>}
      </>}
    </div>
  );
}
