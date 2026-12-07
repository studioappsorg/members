import { useState } from 'preact/hooks';
import { api, type Session } from '../api';
import { Brand } from '../nav';
import { Button, Field, Notice, useSubmit } from '../ui';

/** First run: the install's administrator and its first account. */
export function Setup({ onDone }: { onDone: (session: Session) => void }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [account, setAccount] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    onDone(await api<Session>('/auth/setup', 'POST', { name, email, password, account }));
  });
  return (
    <main class="auth">
      <form class="card auth__card" onSubmit={onSubmit}>
        <Brand />
        <h1>Set up Members</h1>
        <p class="muted">You'll be the administrator of this install and the owner of its first account.</p>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Your name" value={name} onValue={setName} required autoComplete="name" />
        <Field label="Email" type="email" value={email} onValue={setEmail} required autoComplete="username" />
        <Field label="Password" type="password" value={password} onValue={setPassword} required autoComplete="new-password"
               hint="At least 10 characters." />
        <Field label="Business name" value={account} onValue={setAccount} placeholder="My business" />
        <Button type="submit" variant="primary" busy={busy}>Get started</Button>
      </form>
    </main>
  );
}
