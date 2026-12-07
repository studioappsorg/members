/** On a product: what people also get when they buy it. */

import { useState } from 'preact/hooks';
import { api, type Included, type Product } from './api';
import { formatDay } from './accountSettings';
import { Button, Field, Loading, Notice, Select, useLoad, useSubmit } from './ui';

const day = (d: string) => formatDay(new Date(`${d}T00:00:00`));

function terms(i: Included): string {
  const long = i.months ? `for ${i.months} ${i.months === 1 ? 'month' : 'months'}` : i.days ? `for ${i.days} days` : 'for good';
  const when = i.from_date && i.to_date ? `, if bought ${day(i.from_date)} to ${day(i.to_date)}` : i.to_date ? `, if bought by ${day(i.to_date)}` : i.from_date ? `, if bought from ${day(i.from_date)}` : '';
  return long + when;
}

export function Pack({ product }: { product: Product }) {
  const [result, reload] = useLoad(async () => {
    const [now, all] = await Promise.all([api<{ data: Included[] }>(`/products/${product.id}/includes`), api<{ data: Product[] }>('/products')]);
    return { now: now.data, all: all.data.filter((p) => p.id !== product.id) };
  }, [product.id]);
  const save = (next: Included[]) => api(`/products/${product.id}/includes`, 'PUT', { includes: next.map(({ included_id, days, months, from_date, to_date }) => ({ included_id, days, months, from_date, to_date })) }).then(reload);
  return (
    <section class="card form-card">
      <h2>People who buy it also get</h2>
      <Loading result={result}>{() => result.state === 'ready' && (
        <>
          {result.data.now.length === 0 && <p class="muted">Nothing. Add a bonus to make a promotion.</p>}
          <ul class="plain-list">{result.data.now.map((i) => (
            <li key={i.included_id}><span><strong>{i.name}</strong> <span class="muted small">{terms(i)}</span></span>
              <Button variant="danger" onClick={() => void save(result.data.now.filter((x) => x !== i))}>Remove</Button></li>
          ))}</ul>
          <Add choices={result.data.all.filter((p) => !result.data.now.some((i) => i.included_id === p.id))} onAdd={(i) => save([...result.data.now, i])} />
        </>
      )}</Loading>
    </section>
  );
}

function Add({ choices, onAdd }: { choices: Product[]; onAdd: (i: Included) => Promise<unknown> }) {
  const [id, setId] = useState('');
  const [how, setHow] = useState('good');
  const [n, setN] = useState('3');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await onAdd({ included_id: id, name: '', days: how === 'days' ? Number(n) : null, months: how === 'months' ? Number(n) : null, from_date: from || null, to_date: to || null });
    setId('');
  });
  if (!choices.length) return null;
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <Select label="Add a bonus" value={id} onValue={setId} options={[['', 'Choose a product'], ...choices.map((p): [string, string] => [p.id, p.name])]} />
      {id && <>
        <div class="form-grid">
          <Select label="They keep it" value={how} onValue={setHow} options={[['good', 'For good'], ['months', 'For some months'], ['days', 'For some days']]} />
          {how !== 'good' && <Field label={how === 'months' ? 'Months' : 'Days'} type="number" value={n} onValue={setN} required />}
          <label class="field"><span>Only if bought from</span><input type="date" value={from} onInput={(e) => setFrom(e.currentTarget.value)} /></label>
          <label class="field"><span>to</span><input type="date" value={to} onInput={(e) => setTo(e.currentTarget.value)} /></label>
        </div>
        <div><Button type="submit" variant="primary" busy={busy}>Add</Button></div>
      </>}
    </form>
  );
}
