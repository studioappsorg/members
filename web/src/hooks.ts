/** Small hooks shared by screens: titles for the browser tab, and the account's logins. */

import { useEffect, useState } from 'preact/hooks';
import { all, type Member } from './api';

/** Sets the browser tab title. */
export function useTitle(title: string | null | undefined): void {
  useEffect(() => {
    if (!title) return;
    document.title = `${title} · Members`;
  }, [title]);
}

let membersCache: Promise<Member[]> | null = null;

export function resetMembers(): void {
  membersCache = null;
}

/** The logins in the open account (for owner names and pickers). */
export function useMembers(): Member[] {
  const [members, setMembers] = useState<Member[]>([]);
  useEffect(() => {
    membersCache ??= all<Member>('/users').catch(() => []);
    void membersCache.then(setMembers);
  }, []);
  return members;
}

export function memberName(members: Member[], id: string | null | undefined): string {
  if (!id) return '';
  const found = members.find((m) => m.id === id);
  return found ? found.name || found.email : '';
}

/** Warn before leaving the page with unsaved changes. */
export function useDirty(dirty: boolean): void {
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
}
