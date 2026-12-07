/** On a product: what having it opens. */

import { useState } from 'preact/hooks';
import { api, type Product, type Unlock, type UnlockKind } from './api';
import { describe, Loading, Notice, useLoad } from './ui';

const KIND: Record<UnlockKind, string> = { collection: 'Pages', file: 'File', programme: 'Course', series: 'Live sessions' };
const SOURCES: Array<[UnlockKind, string]> = [['file', '/files'], ['collection', '/collections'], ['programme', '/programmes'], ['series', '/series']];

export function Opens({ product }: { product: Product }) {
  const [result, reload] = useLoad(async () => {
    const [now, ...lists] = await Promise.all([
      api<{ data: Unlock[] }>(`/products/${product.id}/unlocks`),
      ...SOURCES.map(([, path]) => api<{ data: Array<{ id: string; title: string }> }>(path)),
    ]);
    return { now: now.data, all: SOURCES.flatMap(([kind], n) => lists[n]!.data.map((x): Unlock => ({ kind, target_id: x.id, title: x.title }))) };
  }, [product.id]);
  return (
    <section class="card form-card">
      <h2>What it opens</h2>
      <Loading result={result}>{() => result.state === 'ready' && <List product={product} now={result.data.now} all={result.data.all} reload={reload} />}</Loading>
    </section>
  );
}

function List({ product, now, all, reload }: { product: Product; now: Unlock[]; all: Unlock[]; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const save = (next: Unlock[]) => {
    setError(null);
    api(`/products/${product.id}/unlocks`, 'PUT', { unlocks: next.map(({ kind, target_id }) => ({ kind, target_id })) })
      .then(reload).catch((e) => setError(describe(e)));
  };
  const move = (n: number, by: number) => { const next = [...now]; const [x] = next.splice(n, 1); next.splice(n + by, 0, x!); save(next); };
  const left = all.filter((a) => !now.some((u) => u.target_id === a.target_id));
  return (
    <>
      {error && <Notice tone="error">{error}</Notice>}
      {now.length === 0 && <p class="muted">Nothing yet. Choose what people get.</p>}
      <ul class="plain-list">{now.map((u, n) => (
        <li key={u.target_id}><span>{u.title} <span class="muted small">{KIND[u.kind]}</span></span>
          <span class="row-actions">
            <button type="button" class="icon-btn" aria-label={`Move ${u.title} up`} disabled={n === 0} onClick={() => move(n, -1)}>↑</button>
            <button type="button" class="icon-btn" aria-label={`Move ${u.title} down`} disabled={n === now.length - 1} onClick={() => move(n, 1)}>↓</button>
            <button type="button" class="icon-btn" aria-label={`Remove ${u.title}`} onClick={() => save(now.filter((x) => x !== u))}>×</button>
          </span></li>
      ))}</ul>
      {left.length > 0 && (
        <label class="field"><span>Add</span><select value="" onChange={(e) => { const u = left.find((x) => x.target_id === e.currentTarget.value); if (u) save([...now, u]); }}>
          <option value="">Choose…</option>
          {(Object.keys(KIND) as UnlockKind[]).map((k) => left.some((u) => u.kind === k) && (
            <optgroup key={k} label={KIND[k]}>{left.filter((u) => u.kind === k).map((u) => <option key={u.target_id} value={u.target_id}>{u.title}</option>)}</optgroup>
          ))}
        </select></label>
      )}
    </>
  );
}
