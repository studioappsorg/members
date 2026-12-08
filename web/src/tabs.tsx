/** A screen's tabs, from the shared kit. Each is in the address (?tab=payments), but the first has the plain one. */

import { Tabs as UiTabs } from '@studioapps/ui';
import type { ComponentChildren } from 'preact';
import { usePath, useQuery } from './router';

export type Tab = [key: string, label: string, render: () => ComponentChildren];

/** `was`: tabs that have moved into another, so their old addresses still work. */
export function Tabs({ tabs, label, was = {} }: { tabs: Tab[]; label: string; was?: Record<string, string> }) {
  const path = usePath();
  const wanted = useQuery().get('tab') ?? '';
  const tab = was[wanted] ?? wanted;
  return (
    <UiTabs label={label} address={tab ? `${path}?tab=${tab}` : path}
            tabs={tabs.map(([key, name, render], n) => [n ? `${path}?tab=${key}` : path, name, render])} />
  );
}
