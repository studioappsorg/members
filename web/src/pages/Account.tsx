/** Your own login: name and password. Behind StudioHub these are the hub's. */

import { useState } from 'preact/hooks';
import { api } from '../api';
import { useTitle } from '../hooks';
import { useSession } from '../session';
import { Button, Field, Notice, PageHeader, useSubmit } from '../ui';

export function Account() {
  useTitle('Your login');
  const { session, updateUser } = useSession();
  const [name, setName] = useState(session.user.name);
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const profile = useSubmit(async () => {
    updateUser(await api('/auth/me', 'PATCH', { name }));
    setMessage('Name saved.');
  });
  const password = useSubmit(async () => {
    await api('/auth/password', 'POST', { current_password: current, new_password: next });
    setCurrent(''); setNext('');
    setMessage('Password changed. Other sessions have been logged out.');
  });
  return (
    <>
      <PageHeader title="Your login" intro={session.user.email} />
      {message && <Notice tone="success">{message}</Notice>}
      <div class="columns">
        <form class="card form-card" onSubmit={profile.onSubmit}>
          <h2>Name</h2>
          {profile.error && <Notice tone="error">{profile.error}</Notice>}
          <Field label="Your name" value={name} onValue={setName} required />
          <div><Button type="submit" variant="primary" busy={profile.busy}>Save</Button></div>
        </form>
        <form class="card form-card" onSubmit={password.onSubmit}>
          <h2>Password</h2>
          {password.error && <Notice tone="error">{password.error}</Notice>}
          <Field label="Current password" type="password" value={current} onValue={setCurrent} required autoComplete="current-password" />
          <Field label="New password" type="password" value={next} onValue={setNext} required autoComplete="new-password" hint="At least 10 characters." />
          <div><Button type="submit" variant="primary" busy={password.busy}>Change password</Button></div>
        </form>
      </div>
    </>
  );
}
