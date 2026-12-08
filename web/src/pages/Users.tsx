import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { roleName } from '../accountSettings';
import { api, type Member } from '../api';
import { ask, FormBox } from '../box';
import { resetMembers, useTitle } from '../hooks';
import { useHub, useIsOwner, useSession } from '../session';
import { Button, describe, Field, formatDate, Loading, Notice, PageHeader, Select, useLoad, useSubmit } from '../ui';

export function Users() {
  useTitle('Users');
  const hub = useHub();
  const owner = useIsOwner() && !hub; // behind StudioHub, people and roles are changed there
  const { session } = useSession();
  const [result, reload] = useLoad(() => api<{ data: Member[] }>('/users'));
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const remove = async (m: Member) => {
    if (await ask(`Remove ${m.name || m.email}?`, 'Remove them', 'They can’t open this account any more. What they did stays.')) act(() => api(`/users/${m.id}`, 'DELETE'));
  };
  const changed = () => { resetMembers(); reload(); };
  const act = (work: () => Promise<unknown>) => {
    setError(null);
    work().then(changed).catch((e: unknown) => setError(describe(e)));
  };
  return (
    <>
      <PageHeader title="Users" intro={hub
        ? 'The people who can open Members in this account. Add people and change their roles in StudioHub.'
        : 'The people who log in to this account. Owners run Settings and add users.'}
                  actions={owner && <Button variant="primary" onClick={() => setAdding(true)}>Add someone</Button>} />
      {done && <Notice tone="success">{done}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (
        <Pages items={result.data.data.filter((m) => !hub || m.active !== false)} row={50}>{(shown) => <table class="table">
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last login</th>{owner && <th><span class="sr-only">Actions</span></th>}</tr></thead>
          <tbody>
            {shown.map((m) => (
              <tr key={m.id}>
                <td>{m.name}{m.id === session.user.id && <span class="badge">You</span>}</td>
                <td>{m.email}</td>
                <td>{owner && m.id !== session.user.id
                  ? <select value={m.role} aria-label="Role" onChange={(e) => act(() => api(`/users/${m.id}`, 'PATCH', { role: e.currentTarget.value }))}>
                      <option value="user">{roleName('user')}</option><option value="owner">{roleName('owner')}</option>
                    </select>
                  : roleName(m.role)}</td>
                <td class="muted small">{formatDate(m.last_login_at)}</td>
                {owner && <td class="table__actions">{m.id !== session.user.id &&
                  <span class="row-actions"><Button variant="danger" onClick={() => void remove(m)}>Remove</Button></span>}</td>}
              </tr>
            ))}
          </tbody>
        </table>}</Pages>
      )}</Loading>
      {adding && <AddUser onClose={() => setAdding(false)} onAdded={(words) => { setDone(words); setAdding(false); changed(); }} />}
    </>
  );
}

function AddUser({ onAdded, onClose }: { onAdded: (words: string) => void; onClose: () => void }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('user');
  const { busy, error, onSubmit } = useSubmit(async () => {
    const added = await api<Member & { new_login: boolean }>('/users', 'POST', { name, email, password, role });
    onAdded(added.new_login
      ? `${added.email} can now log in with the starting password you chose. Ask them to change it from their account page.`
      : `${added.email} already had a login here and has been added to this account.`);
  });
  return (
    <FormBox title="Add someone" action="Add" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <div class="form-grid">
        <Field label="Name" value={name} onValue={setName} required />
        <Field label="Email" type="email" value={email} onValue={setEmail} required />
        <Field label="Starting password" type="password" value={password} onValue={setPassword} autoComplete="new-password"
               hint="Not needed if they already log in to this install." />
        <Select label="Role" value={role} onValue={setRole} options={[['user', roleName('user')], ['owner', roleName('owner')]]} />
      </div>
    </FormBox>
  );
}
