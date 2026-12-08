/**
 * A small client-side router: the address bar is the state. The server answers every app
 * path with index.html, so links, reloads and bookmarks all work. Paths used in the app
 * ("/products/prd_1") don't include the base path; the router adds it.
 */

import type { ComponentChildren } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { fromUrl, toUrl } from './base';

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());
window.addEventListener('popstate', notify);

type LeaveGuard = () => Promise<unknown> | void;
let leaveGuard: LeaveGuard | null = null;

/** Lets a screen finish something (like saving) before the app moves to another screen. */
export function onLeave(guard: LeaveGuard): () => void {
  leaveGuard = guard;
  return () => {
    if (leaveGuard === guard) leaveGuard = null;
  };
}

/** The real address for an app path. */
export function href(to: string): string {
  const [pathPart, query = ''] = to.split('?', 2) as [string, string?];
  return toUrl(pathPart) + (query ? `?${query}` : '');
}

/** Go to `to` within the app, once any `onLeave` guard has finished. */
export function navigate(to: string, { replace = false } = {}): void {
  const target = href(to);
  if (target === location.pathname + location.search) return;
  const go = () => {
    history[replace ? 'replaceState' : 'pushState'](null, '', target);
    notify();
  };
  const guard = leaveGuard;
  if (!guard) return go();
  leaveGuard = null;
  Promise.resolve()
    .then(guard)
    .catch(() => undefined)
    .finally(go);
}

/** Subscribe to route changes. */
export function onRouteChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function usePath(): string {
  const [path, setPath] = useState(fromUrl(location.pathname));
  useEffect(() => onRouteChange(() => setPath(fromUrl(location.pathname))), []);
  return path;
}

/** The current query string's values; updates with navigation. */
export function useQuery(): URLSearchParams {
  const [search, setSearch] = useState(location.search);
  useEffect(() => onRouteChange(() => setSearch(location.search)), []);
  return new URLSearchParams(search);
}

/** Where the app is now: the path, and the tab that's open. */
export function useAddress(): string {
  const path = usePath();
  const tab = useQuery().get('tab');
  return tab ? `${path}?tab=${tab}` : path;
}

/** `match('/products/:id', '/products/prd_1')` → `{ id: 'prd_1' }`; null when it doesn't match. */
export function match(pattern: string, path: string): Record<string, string> | null {
  const want = pattern.split('/').filter(Boolean);
  const got = path.split('/').filter(Boolean);
  if (want.length !== got.length) return null;
  const params: Record<string, string> = {};
  for (const [i, part] of want.entries()) {
    if (part.startsWith(':')) params[part.slice(1)] = decodeURIComponent(got[i]!);
    else if (part !== got[i]) return null;
  }
  return params;
}

/** For a table row: clicking anywhere on it opens what its link does. */
export function rowLink(to: string) {
  return { class: 'is-link', onClick: (event: MouseEvent) => { if (!(event.target as Element).closest('a, button, input, label')) navigate(to); } };
}

interface LinkProps {
  href: string;
  children: ComponentChildren;
  class?: string;
  title?: string;
  'aria-current'?: 'page';
  'aria-label'?: string;
}

/** An ordinary link that navigates in-app on a plain left click. */
export function Link({ href: to, children, ...rest }: LinkProps) {
  const onClick = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(to);
  };
  return (
    <a href={href(to)} onClick={onClick} {...rest}>
      {children}
    </a>
  );
}
