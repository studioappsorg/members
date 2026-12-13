/**
 * Members ·
 * web/src/credits.tsx
 *
 * Credits on the staff screens: what a member has, every change, and giving or taking some by
 * hand; and what a product gives.
 *
 * Copyright (c) 2026 Gavin Melhuish
 * MIT License; see LICENSE in the project root.
 * SPDX-License-Identifier: MIT
 */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { formatDay } from './accountSettings';
import { api, type CreditLine, type CreditMove, type Credits } from './api';
import { FormBox } from './box';
import { Button, Field, formatDate, Loading, Select, useLoad, useSubmit } from './ui';

/** "class" / "classes"; other kinds as "workshop credit(s)". */
export function creditLabel(kind: string, n?: number | null): string {
  const one = n === 1;
  if (kind === 'class') return one ? 'class' : 'classes';
  return one ? `${kind} credit` : `${kind} credits`;
}

const day = (iso: string | null) => (iso ? formatDay(new Date(iso)) : '');

export function balanceText(c: CreditLine): string {
  if (c.unlimited) return `Unlimited ${creditLabel(c.kind)}${c.unlimited_until ? ` until ${day(c.unlimited_until)}` : ''}`;
  const left = `${c.available} ${creditLabel(c.kind, c.available)} left`;
  return c.next_expiry && c.available ? `${left}, ${c.expiring < c.available ? `${c.expiring} ` : ''}use by ${day(c.next_expiry)}` : left;
}

const ACTIONS: Record<string, string> = {
  batch: 'Given', removed: 'Taken away with the purchase', held: 'Booked', used: 'Used', returned: 'Given back (cancelled in time)',
  restored: 'Given back by staff', given: 'Given by staff', taken: 'Taken by staff',
};

function moveText(h: CreditMove): string {
  if (h.action === 'batch' || h.action === 'removed') {
    const n = h.unlimited ? `Unlimited ${creditLabel(h.kind)}` : `${h.change} ${creditLabel(h.kind, h.change)}`;
    const why = h.source === 'renewal' ? ' for the new period' : h.source === 'staff' ? '' : '';
    return `${ACTIONS[h.action]}: ${n}${why}${h.detail ? ` (${h.detail})` : ''}${h.expires_at && h.action === 'batch' ? `, until ${day(h.expires_at)}` : ''}`;
  }
  const n = Math.abs(h.change);
  const count = h.action === 'used' ? '' : n ? ` ${n} ${creditLabel(h.kind, n)}` : '';
  return `${ACTIONS[h.action] ?? h.action}${count}${h.detail ? `: ${h.detail}` : ''}`;
}

export function MemberCredits({ memberId }: { memberId: string }) {
  const [result, reload] = useLoad(() => api<Credits>(`/members/${memberId}/credits`), [memberId]);
  const [changing, setChanging] = useState(false);
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>Credits</h2><Button variant="primary" onClick={() => setChanging(true)}>Give or take credits</Button></div>
      <Loading result={result}>{() => result.state === 'ready' && (
        <>
          {result.data.balance.length === 0
            ? <p class="muted">None. Packs and memberships that give classes add them when they're bought.</p>
            : <ul class="plain-list">{result.data.balance.map((c) => (
              <li key={c.kind}><span><strong>{balanceText(c)}</strong>{c.held > 0 && <span class="muted small"> · {c.held} booked</span>}</span></li>
            ))}</ul>}
          <h3>Every change</h3>
          {result.data.history.length === 0 && <p class="muted">Nothing yet.</p>}
          <Pages items={result.data.history} row={58} head={0}>{(shown) => <ul class="plain-list history">{shown.map((h, n) => (
            <li key={`${h.at}-${n}`}><span>{moveText(h)}{h.note && <span class="muted"> · {h.note}</span>}<div class="muted small">{h.by ? `${h.by} · ` : ''}{formatDate(h.at)}</div></span></li>
          ))}</ul>}</Pages>
        </>
      )}</Loading>
      {changing && <Adjust memberId={memberId} onClose={() => setChanging(false)} onDone={() => { setChanging(false); reload(); }} />}
    </section>
  );
}

function Adjust({ memberId, onDone, onClose }: { memberId: string; onDone: () => void; onClose: () => void }) {
  const [how, setHow] = useState('give');
  const [count, setCount] = useState('1');
  const [kind, setKind] = useState('class');
  const [until, setUntil] = useState('');
  const [note, setNote] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    const n = Math.round(Number(count));
    await api(`/members/${memberId}/credits`, 'POST', { kind: kind.trim().toLowerCase() || 'class', change: how === 'give' ? n : -n, note, until: how === 'give' && until ? until : null });
    onDone();
  });
  return (
    <FormBox title="Give or take credits" intro="They see the change and your reason in their history." action={how === 'give' ? 'Give' : 'Take'} busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <div class="form-grid">
        <Select label="What to do" value={how} onValue={setHow} options={[['give', 'Give credits'], ['take', 'Take credits']]} />
        <Field label="How many" type="number" min={1} max={1000} value={count} onValue={setCount} required />
        {how === 'give' && <label class="field"><span>Use by (optional)</span><input type="date" value={until} onInput={(e) => setUntil(e.currentTarget.value)} /><small class="muted">Leave empty and they don't run out.</small></label>}
        <Field label="Kind" value={kind} onValue={setKind} hint="Usually class." />
      </div>
      <Field label="Why" value={note} onValue={setNote} required placeholder="Make-up class for the cancelled Tuesday" />
    </FormBox>
  );
}

/** On a product: what each purchase (or paid month) gives. */
export function CreditFields({ credits, unlimited, kind, onChange }: {
  credits: number | null; unlimited: boolean; kind: string;
  onChange: (v: { credits: number | null; credits_unlimited: boolean; credit_kind: string }) => void;
}) {
  const how = unlimited ? 'unlimited' : credits ? 'count' : 'none';
  const set = (next: Partial<{ credits: number | null; credits_unlimited: boolean; credit_kind: string }>) =>
    onChange({ credits, credits_unlimited: unlimited, credit_kind: kind, ...next });
  return (
    <div class="form-grid">
      <Select label="Classes it lets them book" value={how} onValue={(v) => set(v === 'unlimited' ? { credits: null, credits_unlimited: true } : v === 'count' ? { credits: credits || 10, credits_unlimited: false } : { credits: null, credits_unlimited: false })}
        options={[['none', 'None'], ['count', 'A number of classes'], ['unlimited', 'As many as they like']]} />
      {how === 'count' && <Field label="How many" type="number" min={1} max={1000} value={String(credits ?? '')} onValue={(n) => set({ credits: n ? Number(n) : null })}
        hint="For each purchase, or each paid month of a membership. They last as long as the purchase." />}
      {how !== 'none' && <Field label="Kind" value={kind} onValue={(v) => set({ credit_kind: v.trim().toLowerCase() })} hint="Usually class. Bookings uses it to match class types." />}
    </div>
  );
}
