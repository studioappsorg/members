/** Announcements on members' dashboards, and questions they've asked from lessons. */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { api, type Announcement, type Product, type Question } from '../api';
import { ask, FormBox } from '../box';
import { formatDay } from '../accountSettings';
import { Link } from '../router';
import { Button, Checkbox, describe, EmptyState, Field, formatDate, Loading, Notice, TextArea, useLoad, useSubmit } from '../ui';

export function Announcements() {
  const [adding, setAdding] = useState(false);
  const [result, reload] = useLoad(async () => {
    const [news, products] = await Promise.all([api<{ data: Announcement[] }>('/announcements'), api<{ data: Product[] }>('/products')]);
    return { news: news.data, products: products.data };
  });
  const [error, setError] = useState<string | null>(null);
  const remove = async (a: Announcement) => { if (await ask(`Delete ${a.title}?`, 'Delete it')) { setError(null); api(`/announcements/${a.id}`, 'DELETE').then(reload).catch((e) => setError(describe(e))); } };
  return (
    <Loading result={result}>{() => result.state === 'ready' && (
      <>
        <div class="toolbar"><Button variant="primary" onClick={() => setAdding(true)}>Add an announcement</Button></div>
        {error && <Notice tone="error">{error}</Notice>}
        {result.data.news.length === 0 ? <EmptyState title="No announcements yet"><p>They show on your members' dashboards.</p></EmptyState> : (
          <section class="card"><Pages items={result.data.news} row={58} head={30}>{(shown) => <ul class="plain-list">{shown.map((a) => (
            <li key={a.id}><span><strong>{a.title}</strong>{!a.showing && <span class="badge badge--grey">Not showing</span>}<div class="muted small">{a.products.length ? result.data.products.filter((p) => a.products.includes(p.id)).map((p) => p.name).join(', ') : 'Everyone'} · from {formatDay(new Date(a.starts_at))}{a.ends_at && ` to ${formatDay(new Date(a.ends_at))}`}</div></span>
              <Button variant="danger" onClick={() => void remove(a)}>Delete</Button></li>
          ))}</ul>}</Pages></section>
        )}
        {adding && <New products={result.data.products} onDone={() => { setAdding(false); reload(); }} onClose={() => setAdding(false)} />}
      </>
    )}</Loading>
  );
}

function New({ products, onDone, onClose }: { products: Product[]; onDone: () => void; onClose: () => void }) {
  const [v, setV] = useState({ title: '', body: '', products: [] as string[], starts_on: '', ends_on: '' });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/announcements', 'POST', { ...v, starts_on: v.starts_on || null, ends_on: v.ends_on || null }); onDone(); });
  return (
    <FormBox title="Add an announcement" intro="It shows on members’ dashboards. It isn’t emailed." action="Announce" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
      <TextArea label="Words" value={v.body} onValue={(body) => set({ body })} hint="Markdown works." />
      <div class="form-grid">
        <label class="field"><span>Show from</span><input type="date" value={v.starts_on} onInput={(e) => set({ starts_on: e.currentTarget.value })} /><small class="muted">Blank: now.</small></label>
        <label class="field"><span>Until</span><input type="date" value={v.ends_on} onInput={(e) => set({ ends_on: e.currentTarget.value })} /><small class="muted">Blank: until you delete it.</small></label>
      </div>
      {products.length > 0 && <div class="field"><span>Only for people who have (tick none for everyone)</span>{products.map((p) => <Checkbox key={p.id} label={p.name} checked={v.products.includes(p.id)} onChecked={(on) => set({ products: on ? [...v.products, p.id] : v.products.filter((x) => x !== p.id) })} />)}</div>}
    </FormBox>
  );
}

export function Questions() {
  const [error, setError] = useState<string | null>(null);
  const [answered, setAnswered] = useState(false);
  const [result, reload] = useLoad(() => api<{ data: Question[] }>(`/questions?answered=${answered}`), [answered]);
  return (
    <>
      <div class="toolbar"><div class="segmented" role="group" aria-label="Which questions">{([[false, 'To answer'], [true, 'Answered']] as const).map(([key, name]) => <button key={name} type="button" class={answered === key ? 'is-active' : ''} aria-pressed={answered === key} onClick={() => setAnswered(key)}>{name}</button>)}</div></div>
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No questions"><p>When a member asks something from a lesson, it's emailed to you and kept here.</p></EmptyState> : <Pages items={result.data.data} row={140} head={0}>{(shown) => shown.map((q) => (
        <section class="card" key={q.id}><p><strong><Link href={`/members/${q.member_id}`}>{q.name || q.email}</Link></strong> <span class="muted small">{q.lesson} · {formatDate(q.created_at)}</span></p><p class="pre" style={{ margin: '8px 0 12px' }}>{q.body}</p>
          <span class="row-actions"><a class="btn" href={`mailto:${q.email}?subject=${encodeURIComponent(`Your question: ${q.lesson}`)}`}>Reply by email</a><Button onClick={() => { setError(null); api(`/questions/${q.id}`, 'PATCH', { answered: !answered }).then(reload).catch((e) => setError(describe(e))); }}>{answered ? 'Not answered' : 'Mark answered'}</Button></span></section>
      ))}</Pages>)}</Loading>
    </>
  );
}
