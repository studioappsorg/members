/** A record opened from a list (a person, a booking, a member): in a large box over the list, so
 * nobody has to find their place in the list again. Its address stays its own, so links and
 * bookmarks still work; its page heading becomes the box's. */

import { createContext, type ComponentChildren, type JSX } from 'preact';
import { useContext, useEffect, useId, useRef, useState } from 'preact/hooks';

interface Head {
  title: string;
  intro?: string;
}

const InBox = createContext<((head: Head) => void) | null>(null);

/** Inside a record's box, a page heading gives the box its title (see ui.PageHeader). */
export function useBoxHead(): ((head: Head) => void) | null {
  return useContext(InBox);
}

export interface Opened {
  /** The same for one record whichever of its tabs is open, so the box stays put. */
  key: string;
  /** The list behind it when there wasn't one: a bookmark, or a reload. */
  behind: string;
  show: () => JSX.Element;
}

/** `/people/per_…`, `/people/per_…/tasks` and the like: the list's address, the record's id,
 * and what's after it. Ids are a short prefix, an underscore and letters and numbers. */
export function recordPath(path: string, list: string): { id: string; rest: string } | null {
  const parts = path.split('/').filter(Boolean);
  if (`/${parts[0]}` !== list || !parts[1] || !/^[a-z]{2,4}_[0-9A-Za-z]{10,}$/.test(parts[1])) return null;
  return { id: parts[1], rest: parts.slice(2).join('/') };
}

/** The screen to show: the one the record was opened from, which stays as it was behind it. */
export function useScreen(path: string, opened: Opened | null): string {
  const screen = useRef<string | null>(null);
  if (!opened) screen.current = path;
  return screen.current ?? opened!.behind;
}

export function RecordBox({ onClose, children }: { onClose: () => void; children: ComponentChildren }) {
  const box = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [head, setHead] = useState<Head>({ title: '' });
  useEffect(() => {
    const dialog = box.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog class="ui-modal box-record" ref={box} aria-labelledby={id}
            onCancel={(e) => {
              if (e.target !== box.current) return;
              e.preventDefault();
              onClose();
            }}>
      <header class="ui-modal__head">
        <div>
          <h2 id={id}>{head.title}</h2>
          {head.intro && <p class="ui-modal__intro">{head.intro}</p>}
        </div>
        <button type="button" class="ui-modal__close" aria-label="Close" onClick={onClose}>×</button>
      </header>
      <div class="ui-modal__body">
        <InBox.Provider value={setHead}>{children}</InBox.Provider>
      </div>
    </dialog>
  );
}
