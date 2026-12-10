/** The signed-in layout: the app bar across the top, the current screen with what to do
 * next on its left and how to do it on its right. */

import { openDrawer, Workspace } from '@studioapps/ui';
import type { JSX } from 'preact';
import { useEffect } from 'preact/hooks';
import { RecordBox, recordPath, useScreen, type Opened } from '../recordbox';
import { loadAccountSettings } from '../accountSettings';
import { AppBar, HOME } from '../nav';
import { match, navigate, useAddress, usePath } from '../router';
import { useHub, useSession } from '../session';
import { useHelp, useNextSteps } from '../sides';
import { Account } from './Account';
import { AllAccounts, NoAccount } from './Accounts';
import { NotFound } from './NotFound';
import { CollectionPage, ContentPage, ItemPage } from './Content';
import { CoursePage, LessonPage } from './Courses';
import { SeriesPage } from './Sessions';
import { ImportMembers } from './Import';
import { FilesPage } from './Files';
import { Dashboard } from './Dashboard';
import { CustomerPage, Customers } from './Customers';
import { ProductPage, Products } from './Products';
import { SettingsPage } from './Settings';
import { Users } from './Users';
import { Help } from './Help';
import { Welcome } from './Welcome';
import { useLoad } from '../ui';

type Params = Record<string, string>;

/** Exact patterns, most specific first. */
export const ROUTES: Array<[string, (p: Params) => JSX.Element]> = [
  ['/dashboard', () => <Dashboard />],
  ['/products', () => <Products />],
  ['/content', () => <ContentPage />],
  ['/content/collections/:id', (p) => <CollectionPage key={p.id} id={p.id!} />],
  ['/content/pages/:id', (p) => <ItemPage key={p.id} id={p.id!} />],
  ['/content/courses/:id', (p) => <CoursePage key={p.id} id={p.id!} />],
  ['/content/lessons/:id', (p) => <LessonPage key={p.id} id={p.id!} />],
  ['/content/sessions/:id', (p) => <SeriesPage key={p.id} id={p.id!} />],
  ['/files', () => <FilesPage />],
  ['/members', () => <Customers />],
  ['/members/import', () => <ImportMembers />],
  ['/settings', () => <SettingsPage />],
  ['/users', () => <Users />],
  ['/account', () => <Account />],
  ['/help', () => <Help />],
  ['/welcome', () => <Welcome />],
  ['/accounts', () => <AllAccounts />],
];

/** A product or a member, in a box over its list. */
function opened(path: string): Opened | null {
  for (const [list, show] of [
    ['/products', (id: string) => <ProductPage id={id} />],
    ['/members', (id: string) => <CustomerPage id={id} />],
  ] as Array<[string, (id: string) => JSX.Element]>) {
    const found = recordPath(path, list);
    if (found && !found.rest) return { key: `${list}/${found.id}`, behind: list, show: () => show(found.id) };
  }
  return null;
}

/** Behind StudioHub the install's accounts are the hub's. */
const NOT_BEHIND_HUB = new Set(['/accounts', '/account']);

export function Shell() {
  const { session } = useSession();
  return <AccountScreens key={session.account?.id ?? 'none'} />;
}

function AccountScreens() {
  const { session } = useSession();
  const hub = useHub();
  const rawPath = usePath();
  useEffect(() => {
    if (rawPath === '/') navigate(HOME, { replace: true });
  }, [rawPath]);
  const record = opened(rawPath);
  const path = useScreen(rawPath === '/' ? HOME : rawPath, record);
  const address = useAddress();
  const left = useNextSteps(address);
  const right = useHelp(address === '/' ? HOME : address);
  useEffect(() => openDrawer(null), [address]);
  const [settings] = useLoad(loadAccountSettings);
  if (settings.state === 'loading') return null;

  let page: JSX.Element | null = null;
  if (!session.account && path !== '/account' && path !== '/accounts') page = <NoAccount />;
  else if (!(hub && NOT_BEHIND_HUB.has(path))) {
    for (const [pattern, render] of ROUTES) {
      const params = match(pattern, path);
      if (params) {
        page = render(params);
        break;
      }
    }
  }
  return (
    <div class="shell shell--app">
      <AppBar />
      <Workspace left={left} right={right}>
        <main class="content" key={path}><div class="content__page">{page ?? <NotFound />}</div></main>
      </Workspace>
      {record && <RecordBox key={record.key} onClose={() => navigate(path)}>{record.show()}</RecordBox>}
    </div>
  );
}
