/** The account's settings (owners). Features add their own cards. */

import type { JSX } from 'preact';
import { useState } from 'preact/hooks';
import { loadAccountSettings } from '../accountSettings';
import { api, type AccountSettings, type ApiKey, type GeneralSettings } from '../api';
import { useTitle } from '../hooks';
import { EmailCard } from './SettingsEmail';
import { FilesCard } from './SettingsFiles';
import { CertificateCard } from './SettingsCertificate';
import { ReportsCard, WebhooksCard } from './SettingsApps';
import { StripeCard } from './SettingsStripe';
import { PortalCard } from './SettingsPortal';
import { BackupCard } from './SettingsBackup';
import { useSession } from '../session';
import { Button, Checkbox, CopyText, Field, formatDate, FromHub, Loading, Notice, PageHeader, Select, useLoad, useSubmit } from '../ui';

const WEEKDAYS: Array<[string, string]> = [
  ['1', 'Monday'], ['0', 'Sunday'], ['6', 'Saturday'],
];

const DATE_FORMATS: Array<[string, string]> = [
  ['', "As each person's browser does"], ['dmy', '31/12/2026'], ['mdy', '12/31/2026'], ['ymd', '2026-12-31'],
];

const SECTIONS: Array<[string, string, () => JSX.Element]> = [
  ['set-business', 'Business', () => <Business />],
  ['set-portal', 'Member area', () => <PortalCard />],
  ['set-certificates', 'Certificates', () => <CertificateCard />],
  ['set-payments', 'Payments', () => <StripeCard />],
  ['set-email', 'Email', () => <EmailCard />],
  ['set-files', 'Files', () => <FilesCard />],
  ['set-reports', 'Reports', () => <ReportsCard />],
  ['set-hooks', 'Webhooks', () => <WebhooksCard />],
  ['set-keys', 'API keys', () => <ApiKeys />],
  ['set-backups', 'Backups', () => <BackupCard />],
];

export function SettingsPage() {
  useTitle('Settings');
  return (
    <>
      <PageHeader title="Settings" intro="How Members works for this business." />
      <nav class="jump" aria-label="Settings sections">
        {SECTIONS.map(([id, label]) => (
          <button key={id} type="button" class="chip" onClick={() => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' })}>{label}</button>
        ))}
      </nav>
      <div class="settings">
        {SECTIONS.map(([id, , render]) => <div key={id} id={id} class="settings__group">{render()}</div>)}
      </div>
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
    <>
      <AccountName locked={result.data.settings.locked} />
      <RoleNames initial={result.data.settings.role_names.user} locked={result.data.settings.locked} onSaved={reload} />
      <GeneralForm initial={result.data.settings.general} zones={result.data.zones} locked={result.data.settings.locked} />
    </>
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
  const [name, setName] = useState('');
  const [write, setWrite] = useState(true);
  const [made, setMade] = useState<string | null>(null);
  const { busy, error, onSubmit } = useSubmit(async () => {
    const key = await api<{ token: string }>('/api-keys', 'POST', { name, scopes: write ? ['read', 'write'] : ['read'] });
    setMade(key.token);
    setName('');
    reload();
  });
  const rotate = async (id: string) => {
    if (!confirm('Make a new key in its place? The old one stops working now, so update whatever uses it.')) return;
    const key = await api<{ token: string }>(`/api-keys/${id}/rotate`, 'POST');
    setMade(key.token);
    reload();
  };
  const revoke = async (id: string) => {
    if (!confirm('Revoke this key? Anything using it stops working.')) return;
    await api(`/api-keys/${id}`, 'DELETE');
    reload();
  };
  return (
    <section class="card form-card">
      <h2>API keys</h2>
      <p class="muted small">For scripts, your website and other apps. Each key works on this account only.</p>
      {made && <Notice tone="success">Copy this key now, it won't be shown again: <CopyText text={made} /></Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (
        result.data.data.length === 0 ? <p class="muted">No keys yet.</p> : (
          <ul class="plain-list">
            {result.data.data.map((k) => (
              <li key={k.id}>
                <span><strong>{k.name}</strong> <code>{k.prefix}…</code> <span class="muted small">{k.scopes.join(', ')} · used {formatDate(k.last_used_at)}</span></span>
                <span class="row-actions">
                  <Button onClick={() => void rotate(k.id)}>Replace</Button>
                  <Button variant="danger" onClick={() => void revoke(k.id)}>Revoke</Button>
                </span>
              </li>
            ))}
          </ul>
        )
      )}</Loading>
      <form class="toolbar" onSubmit={onSubmit}>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="New key name" value={name} onValue={setName} required placeholder="e.g. Website" />
        <Checkbox label="Can make changes" checked={write} onChecked={setWrite} />
        <Button type="submit" busy={busy}>Make key</Button>
      </form>
    </section>
  );
}
