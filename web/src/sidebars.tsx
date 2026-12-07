/**
 * What goes in the two side panels, as in Ledger and StudioHub.
 *   Left:  what needs doing. Sample items for now.
 *   Right: help for the screen that's open.
 */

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

const HELP: Array<[prefix: string, title: string, words: string[]]> = [
  ['/dashboard', 'Dashboard', ['How this month is going, and the latest payments.']],
  ['/products', 'Products', ['What people can buy or be given.', 'Each product has prices, and opens files, pages, courses or live sessions.']],
  ['/content', 'Content', ['What members learn, read and join.', 'Add it to a product so people can open it.']],
  ['/files', 'Files', ['What members download.', 'A new version replaces the old one for everyone who has it.']],
  ['/members', 'Members', ['Your customers, and what each can open.', 'Open a member to give or switch off access, or to see what they see.']],
  ['/settings', 'Settings', ['How Members works for this business. Each tab saves on its own.']],
  ['/users', 'Users', ['The people who work in this account.']],
];

export function help(path: string): PanelContent {
  const [, title, words] = HELP.find(([prefix]) => path === prefix || path.startsWith(`${prefix}/`)) ?? ['', 'Members', ['Choose a section along the top.']];
  return {
    title: 'Help',
    body: <><p class="panel-sample">Sample content</p><section class="panel-section help"><h3>{title}</h3>{words.map((w) => <p key={w}>{w}</p>)}</section></>,
  };
}
