/** On a product: what people also get when they buy it. */

import { useState } from 'preact/hooks';
import { api, type Included, type Product } from './api';
import { formatDay } from './accountSettings';
import { FormBox } from './box';
import { Button, describe, Field, Loading, Notice, Select, useLoad, useSubmit } from './ui';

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
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <section class="card form-card">
      <Loading result={result}>{() => {
        if (result.state !== 'ready') return null;
        const { now, all } = result.data;
        const choices = all.filter((p) => !now.some((i) => i.included_id === p.id));
        return (
          <>
            <div class="card__titlebar"><h2>People who buy it also get</h2>{choices.length > 0 && <Button variant="primary" onClick={() => setAdding(true)}>Add a bonus</Button>}</div>
            {error && <Notice tone="error">{error}</Notice>}
            {now.length === 0 && <p class="muted">{choices.length ? 'Nothing. Add a bonus to make a promotion.' : 'Nothing. Once you have another product, you can give it as a bonus.'}</p>}
            <ul class="plain-list">{now.map((i) => (
              <li key={i.included_id}><span><strong>{i.name}</strong> <span class="muted small">{terms(i)}</span></span>
                <Button variant="danger" onClick={() => { setError(null); save(now.filter((x) => x !== i)).catch((e) => setError(describe(e))); }}>Remove</Button></li>
            ))}</ul>
            {adding && <Add choices={choices} onClose={() => setAdding(false)} onAdd={async (i) => { await save([...now, i]); setAdding(false); }} />}
          </>
        );
      }}</Loading>
    </section>
  );
}

function Add({ choices, onAdd, onClose }: { choices: Product[]; onAdd: (i: Included) => Promise<void>; onClose: () => void }) {
  const [id, setId] = useState('');
  const [how, setHow] = useState('good');
  const [n, setN] = useState('3');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const { busy, error, onSubmit } = useSubmit(() =>
    onAdd({ included_id: id, name: '', days: how === 'days' ? Number(n) : null, months: how === 'months' ? Number(n) : null, from_date: from || null, to_date: to || null }));
  return (
    <FormBox title="Add a bonus" intro="Dates are only for a promotion. Leave them empty otherwise." action="Add" busy={busy} disabled={!id} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Select label="What they also get" value={id} onValue={setId} options={[['', 'Choose a product'], ...choices.map((p): [string, string] => [p.id, p.name])]} />
      <div class="form-grid">
        <Select label="They keep it" value={how} onValue={setHow} options={[['good', 'For good'], ['months', 'For some months'], ['days', 'For some days']]} />
        {how !== 'good' ? <Field label={how === 'months' ? 'Months' : 'Days'} type="number" min={1} value={n} onValue={setN} required /> : <span />}
        <label class="field"><span>Only if bought from</span><input type="date" value={from} onInput={(e) => setFrom(e.currentTarget.value)} /></label>
        <label class="field"><span>to</span><input type="date" value={to} onInput={(e) => setTo(e.currentTarget.value)} /></label>
      </div>
    </FormBox>
  );
}
