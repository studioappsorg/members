/**
 * The app bar across the top of every signed-in screen: the logo, every section, the account
 * switcher and your login. Everything is one click away.
 *
 * Behind StudioHub the hub's bar sits above it, with the app switcher, who's signed in and
 * Sign out, so none of those are here.
 */

import { PanelButtons } from '@studioapps/ui';
import { useEffect, useRef, useState } from 'preact/hooks';
import { roleName } from './accountSettings';
import { api, type Session } from './api';
import { Link, navigate, usePath } from './router';
import { useHub, useIsOwner, useSession } from './session';
import { useTheme } from './theme';

export interface NavItem {
  href: string;
  label: string;
  owners?: boolean;
  /** Behind StudioHub, the hub's. */
  alone?: boolean;
}

/** Sections, in order. */
export const NAV: NavItem[] = [
  { href: '/dashboard', label: 'Dashboard' },
  { href: '/products', label: 'Products' },
  { href: '/content', label: 'Content' },
  { href: '/files', label: 'Files' },
  { href: '/members', label: 'Members' },
  { href: '/settings', label: 'Settings', owners: true },
  { href: '/users', label: 'Users', alone: true },
];

export const HOME = '/dashboard';

export function Brand({ link = false }: { link?: boolean }) {
  const mark = (
    <>
      ◉ <span class="brand__accent">Members</span>
    </>
  );
  return link ? <Link href={HOME} class="brand brand--link">{mark}</Link> : <div class="brand">{mark}</div>;
}

export function AppBar() {
  const path = usePath();
  const { session, signOut } = useSession();
  const owner = useIsOwner();
  const hub = useHub();
  const current = (href: string) => path === href || path.startsWith(`${href}/`);

  return (
    <header class="app-bar">
      <Brand link />
      <nav aria-label="Main" class="app-bar__nav">
        {NAV.filter((item) => (owner || !item.owners) && !(hub && item.alone)).map((item) => (
          <Link key={item.href} href={item.href} class={`app-bar__link${current(item.href) ? ' is-active' : ''}`}
                aria-current={current(item.href) ? 'page' : undefined}>
            {item.label}
          </Link>
        ))}
      </nav>
      <div class="app-bar__user">
        <PanelButtons />
        <AccountMenu />
        {!hub ? (
          <Link href="/account" class={`app-bar__link${path === '/account' ? ' is-active' : ''}`}
                aria-current={path === '/account' ? 'page' : undefined}>
            {session.user.name || session.user.email}
          </Link>
        ) : null}
        <ThemeToggle />
        {!hub && (
          <button type="button" class="app-bar__link app-bar__button" onClick={() => void signOut()}>
            Log out
          </button>
        )}
      </div>
    </header>
  );
}

function ThemeToggle() {
  const [theme, setTheme] = useTheme();
  return (
    <button type="button" class="app-bar__link app-bar__button" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Light mode' : 'Dark mode'}>
      {theme === 'dark' ? '☀' : '☾'}
    </button>
  );
}

/** The open account, and a menu to switch to another (or, for the administrator, to see all). */
function AccountMenu() {
  const { session, updateUser, hub } = useSession();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const path = usePath();

  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (!box.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', escape); };
  }, [open]);

  if (hub || (session.accounts.length < 2 && !session.user.is_admin)) {
    return session.account ? <span class="app-bar__account" title={`Your role: ${roleName(session.account.role)}`}>{session.account.name}</span> : null;
  }

  const switchTo = async (id: string) => {
    setError(null);
    try {
      const next = await api<Session>(`/accounts/${id}/open`, 'POST');
      setOpen(false);
      updateUser(next);
      navigate(HOME);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div class="account-menu" ref={box}>
      <button type="button" class="app-bar__link app-bar__button account-menu__button" aria-haspopup="menu"
              aria-expanded={open} onClick={() => setOpen(!open)} title="Switch account">
        {session.account?.name ?? 'No account open'}<span class="account-menu__caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div class="account-menu__panel" role="menu">
          <p class="account-menu__heading">Your accounts</p>
          {session.accounts.map((account) => (
            <button key={account.id} type="button" role="menuitemradio" aria-checked={account.id === session.account?.id}
                    class={`account-menu__item${account.id === session.account?.id ? ' is-current' : ''}`}
                    disabled={account.status !== 'active'} onClick={() => void switchTo(account.id)}>
              <span>{account.name}</span>
              <span class="account-menu__role">{account.status !== 'active' ? 'Suspended' : roleName(account.role)}</span>
            </button>
          ))}
          {session.user.is_admin && (
            <Link href="/accounts" class="account-menu__item account-menu__link">All accounts on this install…</Link>
          )}
          {error && <p class="account-menu__error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}
