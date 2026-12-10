/**
 * Top level: asks the server whether this install needs setting up and who is logged in,
 * then shows the setup screen, the login screen, or the app. Behind StudioHub the hub has
 * already signed the person in, and signing out is the hub's too.
 */

import { useCallback, useEffect, useState } from 'preact/hooks';
import { api, onSessionEnded, setCsrfToken, type AuthStatus, type Session } from './api';
import { resetMembers } from './hooks';
import { Login } from './pages/Login';
import { Setup } from './pages/Setup';
import { Shell } from './pages/Shell';
import { navigate } from './router';
import { SessionContext } from './session';
import { describe, Notice } from './ui';

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'setup' }
  | { kind: 'login' }
  | { kind: 'app'; session: Session };

export function App() {
  const [state, setState] = useState<State>({ kind: 'loading' });

  const [hub, setHub] = useState(false);

  const signedIn = useCallback((session: Session) => {
    setCsrfToken(session.csrf_token);
    resetMembers();
    setState({ kind: 'app', session });
  }, []);

  const signedOut = useCallback(() => {
    setCsrfToken(null);
    setState({ kind: 'login' });
  }, []);

  useEffect(() => {
    onSessionEnded(signedOut);
    api<AuthStatus>('/auth/status')
      .then((status) => {
        setHub(Boolean(status.hub));
        if (status.hub && !status.user) setState({ kind: 'error', message: 'Open Members from StudioHub.' });
        else if (status.setup_required) setState({ kind: 'setup' });
        else if (status.user) signedIn(status.user);
        else setState({ kind: 'login' });
      })
      .catch((error: unknown) => setState({ kind: 'error', message: describe(error) }));
  }, [signedIn, signedOut]);

  switch (state.kind) {
    case 'loading':
      return null;
    case 'error':
      return (
        <main class="auth">
          <Notice tone="error">{state.message}</Notice>
        </main>
      );
    case 'setup':
      return <Setup onDone={(session) => { navigate('/welcome', { replace: true }); signedIn(session); }} />;
    case 'login':
      return <Login onDone={signedIn} />;
    case 'app': {
      const signOut = async () => {
        if (hub) {
          location.assign('/'); // behind StudioHub, signing out is the hub's: its bar has the button
          return;
        }
        await api('/auth/logout', 'POST').catch(() => undefined);
        signedOut();
      };
      return (
        <SessionContext.Provider value={{ session: state.session, signOut, updateUser: signedIn, hub }}>
          <Shell />
        </SessionContext.Provider>
      );
    }
  }
}
