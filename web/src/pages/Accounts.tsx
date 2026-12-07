/** The administrator's view: every account on the install, and starting a new one. */

import { useState } from 'preact/hooks';
import { api, type AdminAccount, type Session } from '../api';
import { useTitle } from '../hooks';
import { HOME } from '../nav';
import { navigate } from '../router';
import { useSession } from '../session';
import { Button, EmptyState, Field, formatDate, Loading, Notice, PageHeader, useLoad, useSubmit } from '../ui';

export function AllAccounts() {
  useTitle('All accounts');
  const { session, updateUser } = useSession();
  const [result, reload] = useLoad(() => (session.user.is_admin ? api<{ data: AdminAccount[] }>('/accounts/all') : Promise.resolve({ data: [] })));
  const [name, setName] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    updateUser(await api<Session>('/accounts', 'POST', { name, open: true }));
    navigate(HOME);
  });
  if (!session.user.is_admin) return <EmptyState title="Only for the install's administrator" />;
  const toggle = async (a: AdminAccount) => {
    await api(`/accounts/${a.id}/status`, 'PATCH', { status: a.status === 'active' ? 'suspended' : 'active' });
    reload();
  };
  const open = async (id: string) => {
    updateUser(await api<Session>(`/accounts/${id}/open`, 'POST'));
    navigate(HOME);
  };
  return (
    <>
      <PageHeader title="All accounts" intro="Every business using this install." />
      <Loading result={result}>{() => result.state === 'ready' && (
        <table class="table">
          <thead><tr><th>Account</th><th>Owners</th><th>Members</th><th>Started</th><th /></tr></thead>
          <tbody>
            {result.data.data.map((a) => (
              <tr key={a.id}>
                <td><strong>{a.name}</strong>{a.status !== 'active' && <span class="badge badge--paused">Suspended</span>}</td>
                <td>{a.owners.join(', ') || '—'}</td>
                <td>{a.members.toLocaleString()}</td>
                <td class="muted small">{formatDate(a.created_at)}</td>
                <td class="table__actions"><span class="row-actions">
                  {a.status === 'active' && <Button onClick={() => void open(a.id)}>Open</Button>}
                  <Button variant="danger" onClick={() => void toggle(a)}>{a.status === 'active' ? 'Suspend' : 'Reactivate'}</Button>
                </span></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}</Loading>
      <form class="card form-card" style={{ marginTop: '20px' }} onSubmit={onSubmit}>
        <h2>Start a new account</h2>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Business name" value={name} onValue={setName} required />
        <div><Button type="submit" variant="primary" busy={busy}>Start account</Button></div>
      </form>
    </>
  );
}

export function NoAccount() {
  return (
    <EmptyState title="No account open">
      <p>You don't belong to any account on this install yet. Ask an owner to add you.</p>
    </EmptyState>
  );
}
