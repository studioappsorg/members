/**
 * What goes in the two side panels, as in Ledger and StudioHub.
 *   Left:  what needs doing. Sample items for now.
 *   Right: how to use the screen that's open.
 */

import { HowToPanel } from './howto';
import type { PanelContent } from './panels';

/** Sample content: these don't come from the account yet. */
const SAMPLE: Array<[tone: 'danger' | 'warning' | 'accent', title: string, detail: string]> = [
  ['danger', 'A renewal failed', 'Alex Example, The Circle'],
  ['warning', '2 questions to answer', 'From Lesson 1'],
  ['accent', 'Live session tomorrow', 'Evening class, 7:00 pm'],
];

export const NEEDS: PanelContent = {
  title: 'Needs attention',
  body: (
    <>
      <p class="panel-sample">Sample content</p>
      <ul class="needs__list">{SAMPLE.map(([tone, title, detail]) => (
        <li key={title} class={`needs__item needs__item--${tone}`}><strong>{title}</strong><div class="needs__detail">{detail}</div></li>
      ))}</ul>
      <section class="panel-section">
        <h3>Recent activity</h3>
        <ul class="needs__list">
          <li class="needs__item">Sam Example joined The Circle<div class="needs__detail">10 minutes ago</div></li>
          <li class="needs__item">Jo Example bought The Handbook<div class="needs__detail">2 hours ago</div></li>
        </ul>
      </section>
    </>
  ),
};

export function help(path: string): PanelContent {
  return { title: 'How to', body: <HowToPanel path={path} /> };
}
