import { useState } from 'preact/hooks';
import { roleName } from '../accountSettings';
import { api, type Member } from '../api';
import { resetMembers, useTitle } from '../hooks';
import { Tabs } from '../tabs';
import { useHub, useIsOwner, useSession } from '../session';
import { Button, Field, formatDate, Loading, Notice, PageHeader, Select, useLoad, useSubmit } from '../ui';

export function Users() {
  useTitle('Users');
  const hub = useHub();
  const owner = useIsOwner() && !hub; // behind StudioHub, people and roles are changed there
  const { session } = useSession();
  const [result, reload] = useLoad(() => api<{ data: Member[] }>('/users'));
  const [error, setError] = useState<string | null>(null);
  const changed = () => { resetMembers(); reload(); };
  const act = (work: () => Promise<unknown>) => {
    setError(null);
    work().then(changed).catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  };
  const list = (
    <Loading result={result}>{() => result.state === 'ready' && (
        <table class="table">
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last login</th>{owner && <th><span class="sr-only">Actions</span></th>}</tr></thead>
          <tbody>
            {result.data.data.filter((m) => !hub || m.active !== false).map((m) => (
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
                  <Button variant="danger" onClick={() => confirm(`Remove ${m.name || m.email} from this account?`) && act(() => api(`/users/${m.id}`, 'DELETE'))}>Remove</Button>}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}</Loading>
  );
  return (
    <>
      <PageHeader title="Users" intro={hub
        ? 'The people who can open Members in this account. Add people and change their roles in StudioHub.'
        : 'The people who log in to this account. Owners run Settings and add users.'} />
      {error && <Notice tone="error">{error}</Notice>}
      {owner ? <Tabs label="Users" tabs={[['users', 'Users', () => list], ['add', 'Add someone', () => <AddUser onAdded={changed} />]]} /> : list}
    </>
  );
}

function AddUser({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('user');
  const [done, setDone] = useState<string | null>(null);
  const { busy, error, onSubmit } = useSubmit(async () => {
    const added = await api<Member & { new_login: boolean }>('/users', 'POST', { name, email, password, role });
    setDone(added.new_login
      ? `${added.email} can now log in with the starting password you chose. Ask them to change it from their account page.`
      : `${added.email} already had a login here and has been added to this account.`);
    setName(''); setEmail(''); setPassword('');
    onAdded();
  });
  return (
    <form class="card form-card add-user" onSubmit={onSubmit}>
      <h2>Add someone</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {done && <Notice tone="success">{done}</Notice>}
      <div class="form-grid">
        <Field label="Name" value={name} onValue={setName} required />
        <Field label="Email" type="email" value={email} onValue={setEmail} required />
        <Field label="Starting password" type="password" value={password} onValue={setPassword} autoComplete="new-password"
               hint="Not needed if they already log in to this install." />
        <Select label="Role" value={role} onValue={setRole} options={[['user', roleName('user')], ['owner', roleName('owner')]]} />
      </div>
      <div><Button type="submit" variant="primary" busy={busy}>Add</Button></div>
    </form>
  );
}
