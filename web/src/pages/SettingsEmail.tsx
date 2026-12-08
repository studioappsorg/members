/** Settings: the mail server Members sends through. */

import { useState } from 'preact/hooks';
import { api, type SmtpSettings } from '../api';
import { useSession } from '../session';
import { Button, describe, Field, FromHub, Loading, Notice, Select, useLoad, useSubmit } from '../ui';

export function EmailCard() {
  const [result, reload] = useLoad(() => api<SmtpSettings>('/settings/smtp'));
  return <Loading result={result}>{() => result.state === 'ready' && <EmailForm initial={result.data} onSaved={reload} />}</Loading>;
}

function EmailForm({ initial, onSaved }: { initial: SmtpSettings; onSaved: () => void }) {
  const { session } = useSession();
  const [v, setV] = useState({ ...initial, port: String(initial.port) });
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setMessage(null); };
  const save = useSubmit(async () => {
    await api('/settings/smtp', 'PUT', {
      host: v.host, port: Number(v.port) || 587, username: v.username, security: v.security,
      from_name: v.from_name, from_email: v.from_email, ...(password ? { password } : {}),
    });
    setPassword('');
    setMessage({ tone: 'success', text: 'Saved.' });
    onSaved();
  });
  const test = async () => {
    try {
      const r = await api<{ ok: boolean; message: string }>('/settings/smtp/test', 'POST', { to: session.user.email });
      setMessage({ tone: r.ok ? 'success' : 'error', text: r.message });
    } catch (e) {
      setMessage({ tone: 'error', text: describe(e) });
    }
  };
  return (
    <form class="card form-card" onSubmit={save.onSubmit}>
      <h2>Email sending</h2>
      <p class="muted small">The mail server for emails to members: sign-in codes, welcomes and reminders. Any SMTP service works (your email provider, Postmark, Mailgun, SMTP2GO, AuthSMTP…).</p>
      {initial.hub.through_hub && (
        <Notice>
          StudioHub sends the emails to members{initial.hub.from_email ? `, from ${initial.hub.from_email}` : ''}. <FromHub href={initial.hub.change_url} />{' '} The mail server below is used only if you tell StudioHub that Members sends its own.
        </Notice>
      )}
      {save.error && <Notice tone="error">{save.error}</Notice>}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div class="form-grid">
        <Field label="SMTP server" value={v.host} onValue={(host) => set({ host })} placeholder="smtp.example.com" />
        <Field label="Port" type="number" value={v.port} onValue={(port) => set({ port })} />
        <Field label="Username" value={v.username} onValue={(username) => set({ username })} autoComplete="off" />
        <Field label="Password" type="password" value={password} onValue={setPassword} autoComplete="new-password"
               hint={initial.password_set ? 'Saved. Type a new one to change it.' : ''} />
        <Select label="Security" value={v.security} onValue={(security) => set({ security: security as SmtpSettings['security'] })}
                options={[['starttls', 'STARTTLS (port 587)'], ['tls', 'TLS (port 465)'], ['none', 'None (testing only)']]} />
        <span />
        <Field label="From name" value={v.from_name} onValue={(from_name) => set({ from_name })} placeholder="Acme" />
        <Field label="From address" type="email" value={v.from_email} onValue={(from_email) => set({ from_email })} placeholder="hello@acme.example" />
      </div>
      <div class="actions">
        <Button type="submit" variant="primary" busy={save.busy}>Save</Button>
        <Button disabled={!initial.configured} onClick={() => void test()}>Send a test to {session.user.email}</Button>
      </div>
    </form>
  );
}
