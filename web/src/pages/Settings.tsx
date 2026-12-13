/** The account's settings (owners). A tab for each part. */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { loadAccountSettings } from '../accountSettings';
import { api, type AccountSettings, type ApiKey, type GeneralSettings, type SmtpSettings } from '../api';
import { ask, FormBox } from '../box';
import { useTitle } from '../hooks';
import { EmailCard } from './SettingsEmail';
import { FilesCard } from './SettingsFiles';
import { CertificateCard } from './SettingsCertificate';
import { ReportsCard, WebhooksCard } from './SettingsApps';
import { PayPalCard } from './SettingsPayPal';
import { StripeCard } from './SettingsStripe';
import { AddressCard, PortalCard } from './SettingsPortal';
import { BackupCard } from './SettingsBackup';
import { BusinessTypes } from '../business';
import { useHub, useIsOwner, useSession } from '../session';
import { Tabs, type Tab } from '../tabs';
import { Button, Checkbox, CopyText, describe, EmptyState, Field, formatDate, FromHub, Loading, Notice, PageHeader, Parts, Select, useLoad, useSubmit } from '../ui';

const WEEKDAYS: Array<[string, string]> = [
  ['1', 'Monday'], ['0', 'Sunday'], ['6', 'Saturday'],
];

const DATE_FORMATS: Array<[string, string]> = [
  ['', "As each person's browser does"], ['dmy', '31/12/2026'], ['mdy', '12/31/2026'], ['ymd', '2026-12-31'],
];

export function SettingsPage() {
  useTitle('Settings');
  const hub = useHub();
  const owner = useIsOwner();
  const [smtp] = useLoad(() => (hub && owner ? api<SmtpSettings>('/settings/smtp') : Promise.resolve(null)));
  if (!owner) return <EmptyState title="Only for owners"><p>Ask an owner if something here needs changing.</p></EmptyState>;
  // Behind StudioHub email is set up there, unless there's a mail server here already.
  const email = !hub || (smtp.state === 'ready' && smtp.data !== null && (!smtp.data.hub.through_hub || Boolean(smtp.data.host)));
  const tabs: Tab[] = [
    ['business', 'Business', () => <Business />],
    ['portal', 'Member area', () => <Parts label="Member area" parts={[['Look and links', () => <PortalCard part="look" />], ['Address', () => <AddressCard />], ["What's on the dashboard", () => <PortalCard part="dashboard" />], ['Certificates', () => <CertificateCard />]]} />],
    ['payments', 'Payments', () => <Parts label="Payments" parts={[['Cards (Stripe)', () => <StripeCard />], ['PayPal', () => <PayPalCard />]]} />],
    ...(email ? [['email', 'Email', () => <EmailCard />] satisfies Tab] : []),
    ['files', 'Files', () => <FilesCard />],
    ['reports', 'Reports', () => <ReportsCard />],
    ['webhooks', 'Webhooks and keys', () => <Parts label="Webhooks and keys" parts={[['Webhooks', () => <WebhooksCard />], ['API keys', () => <ApiKeys />]]} />],
    ['backups', 'Backups', () => <BackupCard />],
  ];
  return (
    <>
      <PageHeader title="Settings" />
      <Tabs label="Settings" tabs={tabs} was={{ business: '', certificates: 'portal', keys: 'webhooks' }} />
    </>
  );
}

/** The account's name, role names, time and money. StudioHub's fields are read-only. */
function Business() {
  const [result, reload] = useLoad(async () => {
    const [settings, zones] = await Promise.all([
      api<AccountSettings>('/settings'),
      api<{ data: string[] }>('/settings/timezones'),
    ]);
    return { settings, zones: zones.data };
  });
  return <Loading result={result}>{() => result.state === 'ready' && (
    <div class="settings">
      <div class="columns"><AccountName locked={result.data.settings.locked} />
      <RoleNames initial={result.data.settings.role_names.user} locked={result.data.settings.locked} onSaved={reload} /></div>
      <section class="card form-card">
        <h2>What you sell</h2>
        <p class="muted">This puts the right kinds of product first when you add one, and sets the words members see.</p>
        <BusinessTypes business={result.data.settings.business} onSaved={reload} />
      </section>
      <GeneralForm initial={result.data.settings.general} zones={result.data.zones} locked={result.data.settings.locked} />
    </div>
  )}</Loading>;
}

type Locked = AccountSettings['locked'];

/** A value that's changed in StudioHub, shown where its field would be. */
function ReadOnly({ label, value, href }: { label: string; value: string; href: string }) {
  return (
    <div class="field">
      <span>{label}</span>
      <strong>{value}</strong>
      <small class="muted"><FromHub href={href} /></small>
    </div>
  );
}

function AccountName({ locked }: { locked: Locked }) {
  const { session, updateUser } = useSession();
  const [name, setName] = useState(session.account?.name ?? '');
  const [saved, setSaved] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api('/accounts/current', 'PATCH', { name });
    updateUser(await api('/auth/me'));
    setSaved(true);
  });
  if (locked.account_name) {
    return (
      <section class="card form-card">
        <h2>Business</h2>
        <ReadOnly label="Account name" value={name} href={locked.account_name} />
      </section>
    );
  }
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Business</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <Field label="Account name" value={name} onValue={(v) => { setName(v); setSaved(false); }} required />
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}

function RoleNames({ initial, locked, onSaved }: { initial: string; locked: Locked; onSaved: () => void }) {
  const [name, setName] = useState(initial === 'User' ? '' : initial);
  const [saved, setSaved] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api('/settings/roles', 'PUT', { user: name });
    await loadAccountSettings();
    setSaved(true);
    onSaved();
  });
  if (locked.role_names) {
    return (
      <section class="card form-card">
        <h2>Role names</h2>
        <ReadOnly label="Everyone but owners is called" value={initial} href={locked.role_names} />
      </section>
    );
  }
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Role names</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <Field label="Everyone but owners is called" value={name} onValue={(v) => { setName(v); setSaved(false); }}
             placeholder="User" hint="For example Staff. Leave it empty for User." />
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}

function GeneralForm({ initial, zones, locked }: { initial: GeneralSettings; zones: string[]; locked: Locked }) {
  const [value, setValue] = useState(initial);
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<GeneralSettings>) => { setValue({ ...value, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => {
    setValue(await api<GeneralSettings>('/settings/general', 'PUT', value));
    await loadAccountSettings();
    setSaved(true);
  });
  const named = (options: Array<[string, string]>, v: string) => options.find(([key]) => key === v)?.[1] ?? v;
  const all = ['timezone', 'currency', 'week_starts', 'date_format'].every((f) => locked[f]);
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Time and money</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <div class="form-grid">
        {locked.timezone ? <ReadOnly label="Time zone" value={value.timezone.replace(/_/g, ' ')} href={locked.timezone} />
          : <Select label="Time zone" value={value.timezone} onValue={(timezone) => set({ timezone })}
                    options={zones.map((z): [string, string] => [z, z.replace(/_/g, ' ')])}
                    hint="Used for dates, sessions and when access ends." />}
        {locked.currency ? <ReadOnly label="Currency" value={value.currency} href={locked.currency} />
          : <Field label="Currency" value={value.currency} onValue={(currency) => set({ currency })} hint="Three letters, e.g. AUD." />}
        {locked.week_starts ? <ReadOnly label="Week starts on" value={named(WEEKDAYS, String(value.week_starts))} href={locked.week_starts} />
          : <Select label="Week starts on" value={String(value.week_starts)} onValue={(v) => set({ week_starts: Number(v) })} options={WEEKDAYS} />}
        {locked.date_format ? <ReadOnly label="Dates" value={named(DATE_FORMATS, value.date_format)} href={locked.date_format} />
          : <Select label="Dates" value={value.date_format} onValue={(v) => set({ date_format: v as GeneralSettings['date_format'] })} options={DATE_FORMATS} />}
      </div>
      {!all && <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>}
    </form>
  );
}

function ApiKeys() {
  const [result, reload] = useLoad(() => api<{ data: ApiKey[] }>('/api-keys'));
  const [adding, setAdding] = useState(false);
  const [made, setMade] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const act = (work: Promise<unknown>) => { setError(null); work.then(reload).catch((e) => setError(describe(e))); };
  const rotate = async (k: ApiKey) => {
    if (await ask(`Replace ${k.name}?`, 'Replace it', 'The old key stops working now, so update whatever uses it.')) act(api<{ token: string }>(`/api-keys/${k.id}/rotate`, 'POST').then((key) => setMade(key.token)));
  };
  const revoke = async (k: ApiKey) => {
    if (await ask(`Revoke ${k.name}?`, 'Revoke it', 'Anything using it stops working.')) act(api(`/api-keys/${k.id}`, 'DELETE'));
  };
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>API keys</h2><Button variant="primary" onClick={() => setAdding(true)}>Make a key</Button></div>
      <p class="muted small">For scripts, your website and other apps. Each key works on this account only.</p>
      {made && <Notice tone="success">Copy this key now, it won't be shown again: <CopyText text={made} /></Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (
        result.data.data.length === 0 ? <p class="muted">No keys yet.</p> : (
          <Pages items={result.data.data} row={46} head={20}>{(shown) => <ul class="plain-list">
            {shown.map((k) => (
              <li key={k.id}>
                <span><strong>{k.name}</strong> <code>{k.prefix}…</code> <span class="muted small">{k.scopes.join(', ')} · used {formatDate(k.last_used_at)}</span></span>
                <span class="row-actions">
                  <Button onClick={() => void rotate(k)}>Replace</Button>
                  <Button variant="danger" onClick={() => void revoke(k)}>Revoke</Button>
                </span>
              </li>
            ))}
          </ul>}</Pages>
        )
      )}</Loading>
      {adding && <NewKey onClose={() => setAdding(false)} onMade={(token) => { setAdding(false); setMade(token); reload(); }} />}
    </section>
  );
}

function NewKey({ onMade, onClose }: { onMade: (token: string) => void; onClose: () => void }) {
  const [name, setName] = useState('');
  const [write, setWrite] = useState(true);
  const { busy, error, onSubmit } = useSubmit(async () => {
    onMade((await api<{ token: string }>('/api-keys', 'POST', { name, scopes: write ? ['read', 'write'] : ['read'] })).token);
  });
  return (
    <FormBox title="Make a key" action="Make key" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="What it's for" value={name} onValue={setName} required placeholder="e.g. Website" />
      <Checkbox label="Can make changes" checked={write} onChecked={setWrite} />
    </FormBox>
  );
}
