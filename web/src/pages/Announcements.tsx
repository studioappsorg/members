/** Announcements on members' dashboards, and questions they've asked from lessons. */

import { useState } from 'preact/hooks';
import { api, type Announcement, type Product, type Question } from '../api';
import { formatDay } from '../accountSettings';
import { Link } from '../router';
import { Button, Checkbox, EmptyState, Field, formatDate, Loading, Notice, TextArea, useLoad, useSubmit } from '../ui';

export function Announcements() {
  const [adding, setAdding] = useState(false);
  const [result, reload] = useLoad(async () => {
    const [news, products] = await Promise.all([api<{ data: Announcement[] }>('/announcements'), api<{ data: Product[] }>('/products')]);
    return { news: news.data, products: products.data };
  });
  return (
    <Loading result={result}>{() => result.state === 'ready' && (
      <>
        {adding ? <New products={result.data.products} onDone={() => { setAdding(false); reload(); }} onCancel={() => setAdding(false)} />
          : <div class="toolbar"><Button variant="primary" onClick={() => setAdding(true)}>Add an announcement</Button></div>}
        {!adding && result.data.news.length === 0 && <EmptyState title="No announcements yet" />}
        {!adding && result.data.news.map((a) => (
          <section class="card" key={a.id}><div class="card__titlebar"><span><strong>{a.title}</strong>{!a.showing && <span class="badge badge--grey">Not showing</span>}<div class="muted small">{a.products.length ? result.data.products.filter((p) => a.products.includes(p.id)).map((p) => p.name).join(', ') : 'Everyone'} · from {formatDay(new Date(a.starts_at))}{a.ends_at && ` to ${formatDay(new Date(a.ends_at))}`}</div></span>
            <Button variant="danger" onClick={() => { if (confirm(`Delete ${a.title}?`)) void api(`/announcements/${a.id}`, 'DELETE').then(reload); }}>Delete</Button></div></section>
        ))}
      </>
    )}</Loading>
  );
}

function New({ products, onDone, onCancel }: { products: Product[]; onDone: () => void; onCancel: () => void }) {
  const blank = { title: '', body: '', products: [] as string[], starts_on: '', ends_on: '' };
  const [v, setV] = useState(blank);
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const { busy, error, onSubmit } = useSubmit(async () => { await api('/announcements', 'POST', { ...v, starts_on: v.starts_on || null, ends_on: v.ends_on || null }); setV(blank); onDone(); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>New announcement</h2>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
      <TextArea label="Words" value={v.body} onValue={(body) => set({ body })} hint="Markdown works. It shows on members' dashboards; it isn't emailed." />
      <div class="form-grid">
        <label class="field"><span>Show from</span><input type="date" value={v.starts_on} onInput={(e) => set({ starts_on: e.currentTarget.value })} /><small class="muted">Blank: now.</small></label>
        <label class="field"><span>Until</span><input type="date" value={v.ends_on} onInput={(e) => set({ ends_on: e.currentTarget.value })} /><small class="muted">Blank: until you delete it.</small></label>
      </div>
      {products.length > 0 && <div class="field"><span>Only for people with (none ticked: everyone)</span>{products.map((p) => <Checkbox key={p.id} label={p.name} checked={v.products.includes(p.id)} onChecked={(on) => set({ products: on ? [...v.products, p.id] : v.products.filter((x) => x !== p.id) })} />)}</div>}
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Announce</Button><Button onClick={onCancel}>Cancel</Button></div>
    </form>
  );
}

export function Questions() {
  const [answered, setAnswered] = useState(false);
  const [result, reload] = useLoad(() => api<{ data: Question[] }>(`/questions?answered=${answered}`), [answered]);
  return (
    <>
      <Checkbox label="Show answered ones" checked={answered} onChecked={setAnswered} />
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No questions"><p>When a member asks something from a lesson, it's emailed to you and kept here.</p></EmptyState> : result.data.data.map((q) => (
        <section class="card" key={q.id}><p><strong><Link href={`/members/${q.member_id}`}>{q.name || q.email}</Link></strong> <span class="muted small">{q.lesson} · {formatDate(q.created_at)}</span></p><p class="pre" style={{ margin: '8px 0 12px' }}>{q.body}</p>
          <span class="row-actions"><a class="btn" href={`mailto:${q.email}?subject=${encodeURIComponent(`Your question: ${q.lesson}`)}`}>Reply by email</a><Button onClick={() => void api(`/questions/${q.id}`, 'PATCH', { answered: !answered }).then(reload)}>{answered ? 'Not answered' : 'Mark answered'}</Button></span></section>
      )))}</Loading>
    </>
  );
}
