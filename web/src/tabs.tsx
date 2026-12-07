/**
 * Pages of a screen, one at a time, so nothing has to be scrolled to. The tab is in the address
 * (?tab=payments), so links, reloads and the back button work. A tab that's been opened stays
 * as it was left, half-typed forms included, while its screen is open.
 */

import type { ComponentChildren } from 'preact';
import { useRef } from 'preact/hooks';
import { navigate, usePath, useQuery } from './router';

export type Tab = [key: string, label: string, render: () => ComponentChildren];

export function Tabs({ tabs, label }: { tabs: Tab[]; label: string }) {
  const path = usePath();
  const wanted = useQuery().get('tab');
  const current = tabs.find(([key]) => key === wanted)?.[0] ?? tabs[0]![0];
  const opened = useRef(new Set<string>());
  opened.current.add(current);
  const list = useRef<HTMLDivElement>(null);
  const open = (key: string) => navigate(`${path}?tab=${key}`);
  const onKeyDown = (event: KeyboardEvent) => {
    const at = tabs.findIndex(([key]) => key === current);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const n = (to + tabs.length) % tabs.length;
    open(tabs[n]![0]);
    (list.current?.children[n] as HTMLElement | undefined)?.focus();
  };
  return (
    <div class="tabpage">
      <div class="tabs" role="tablist" aria-label={label} ref={list} onKeyDown={onKeyDown}>
        {tabs.map(([key, name]) => (
          <button key={key} type="button" role="tab" id={`tab-${key}`} aria-controls={`page-${key}`} aria-selected={key === current}
                  tabIndex={key === current ? 0 : -1} class={key === current ? 'is-active' : ''} onClick={() => open(key)}>{name}</button>
        ))}
      </div>
      {tabs.map(([key, , render]) => opened.current.has(key) && (
        <div key={key} class="tabpage__page" role="tabpanel" id={`page-${key}`} aria-labelledby={`tab-${key}`} hidden={key !== current}>{render()}</div>
      ))}
    </div>
  );
}
