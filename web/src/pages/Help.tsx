/**
 * Members ·
 * web/src/pages/Help.tsx
 *
 * Short answers to the common questions, one click from anywhere.
 *
 * Copyright (c) 2026 Gavin Melhuish
 * MIT License; see LICENSE in the project root.
 * SPDX-License-Identifier: MIT
 */

import type { ComponentChildren } from 'preact';
import { Link } from '../router';
import { useHub } from '../session';
import { PageHeader } from '../ui';

function questions(hub: boolean): Array<[string, ComponentChildren]> {
  return [
    ['What’s the difference between a product and content?', <>Content is what people open: courses, pages, live sessions and files. A product is how they get it: what it costs, and what it opens. Members see nothing until it’s in a product they have.</>],
    ['How do people buy something?', <>Make the product live, then share a price’s link from its Prices tab, or put it on your website. They pay by card or PayPal, and what it opens is theirs straight away.</>],
    ['How do members sign in?', <>With their email address. They’re sent a code; there’s no password to forget. Everyone who buys gets an email with the way in.</>],
    ['How do I give someone something for free?', <>Open them in <Link href="/members">Members</Link> and press Give access. Choose the product, and how long they keep it.</>],
    ['Can I open a course bit by bit?', <>Yes. On the course’s About tab, choose A module at a time (or on a schedule). Members see the rest as it opens.</>],
    ['How do I refund someone?', <>Open them, choose Payments, and press Refund beside the payment. Refunding ends their access to what they bought.</>],
    ['How do I see what a member sees?', <>Open them and press View as member.</>],
    ['Why didn’t an email arrive?', hub
      ? <>Email is set up in StudioHub. Anything that failed shows on the left, under What to do next.</>
      : <>Check <Link href="/settings?tab=email">Settings, Email</Link> and send a test. Anything that failed shows on the left, under What to do next.</>],
    ['Where is my data?', <>On your server. Download a copy any time from <Link href="/settings?tab=backups">Settings, Backups</Link>.</>],
  ];
}

export function Help() {
  const hub = useHub();
  return (
    <>
      <PageHeader title="Help" intro="Quick answers. Click a question." />
      <div class="help">
        {questions(hub).map(([q, a]) => (
          <details class="card" key={q} name="help">
            <summary><strong>{q}</strong></summary>
            <p class="help-answer">{a}</p>
          </details>
        ))}
        <p class="muted small">Getting started again: <Link href="/welcome">the first steps</Link>.</p>
      </div>
    </>
  );
}
