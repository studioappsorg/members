/** What's for sale or given: the list, and one product with its prices. */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { currency } from '../accountSettings';
import { api, type Business, type Price, type PriceKind, type Product, type ProductType, type Template } from '../api';
import { makeFromTemplate, TemplateFields, TemplatePicker } from '../business';
import { CreditFields } from '../credits';
import { ask, FormBox } from '../box';
import { Pack } from '../packs';
import { Opens } from '../opens';
import { useTitle } from '../hooks';
import { describePrice } from '../prices';
import { Link, navigate, rowLink } from '../router';
import { Tabs } from '../tabs';
import { Button, CopyText, describe, EmptyState, Field, Loading, Notice, PageHeader, Select, TextArea, useLoad, useSubmit } from '../ui';

export const TYPES: Array<[ProductType, string]> = [
  ['digital', 'Digital product (files to keep)'], ['membership', 'Membership (ongoing access)'], ['bundle', 'Content bundle (pages or lessons)'],
];
const STATUS = { draft: ['Draft', 'grey'], live: ['Live', 'green'], archived: ['Archived', 'amber'] } as const;

export function StatusBadge({ status }: { status: keyof typeof STATUS }) {
  const [label, colour] = STATUS[status];
  return <span class={`badge badge--${colour}`}>{label}</span>;
}

export function Products() {
  useTitle('Products');
  const [archived, setArchived] = useState(false);
  const [adding, setAdding] = useState(false);
  const [result] = useLoad(() => api<{ data: Product[] }>(`/products?archived=${archived}`), [archived]);
  return (
    <>
      <PageHeader title="Products" intro="What people can buy or be given." actions={<>
        <Button onClick={() => setArchived(!archived)}>{archived ? 'Hide archived' : 'Show archived'}</Button>
        <Button variant="primary" onClick={() => setAdding(true)}>Add a product</Button>
      </>} />
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? (
        <EmptyState title="No products yet"><p>Add a book, a course or a membership.</p></EmptyState>
      ) : (
        <Pages items={result.data.data} row={44}>{(shown) => (
          <table class="table">
            <thead><tr><th>Product</th><th>Members</th><th>Prices</th></tr></thead>
            <tbody>{shown.map((p) => (
              <tr key={p.id} {...rowLink(`/products/${p.id}`)}>
                <td><Link href={`/products/${p.id}`} class="row-link"><strong>{p.name}</strong></Link> <StatusBadge status={p.status} /></td>
                <td>{(p.members ?? 0).toLocaleString()}</td>
                <td class="muted small">{p.prices.filter((x) => x.active).map(describePrice).join(' · ') || 'None yet'}</td>
              </tr>
            ))}</tbody>
          </table>
        )}</Pages>
      ))}</Loading>
      {adding && <NewProduct onClose={() => setAdding(false)} />}
    </>
  );
}

function NewProduct({ onClose }: { onClose: () => void }) {
  const [loaded] = useLoad(() => api<Business>('/settings/business'));
  const [picked, setPicked] = useState<Template | null>(null);
  const [name, setName] = useState('');
  const [amount, setAmount] = useState('');
  const templates = loaded.state === 'ready' ? loaded.data.templates : [];
  const template = picked ?? templates[0] ?? null;
  const { busy, error, onSubmit } = useSubmit(async () => {
    if (!template) return;
    const made = await makeFromTemplate(template, name, amount);
    navigate(`/products/${made.id}`);
  });
  return (
    <FormBox title="Add a product" intro="Choose what kind it is. You can change all of it later." action="Add" busy={busy} disabled={!template} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Loading result={loaded}>{() => template && (
        <>
          <TemplatePicker templates={templates} picked={template.key} onPick={setPicked} />
          <TemplateFields template={template} name={name} onName={setName} amount={amount} onAmount={setAmount} />
        </>
      )}</Loading>
    </FormBox>
  );
}

export function ProductPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<Product>(`/products/${id}`), [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <ProductBody product={result.data} reload={reload} />}</Loading>;
}

function ProductBody({ product, reload }: { product: Product; reload: () => void }) {
  useTitle(product.name);
  const [error, setError] = useState<string | null>(null);
  const status = (next: Product['status']) => { api(`/products/${product.id}`, 'PATCH', { status: next }).then(reload).catch((e) => setError(describe(e))); };
  return (
    <>
      <p class="crumbs"><Link href="/products">← Products</Link></p>
      <PageHeader title={product.name} actions={<>
        {product.status !== 'live' && <Button variant="primary" onClick={() => status('live')}>Make it live</Button>}
        {product.status === 'live' && <Button onClick={() => status('draft')}>Take off sale</Button>}
        {product.status !== 'archived' && <Button onClick={() => status('archived')}>Archive</Button>}
      </>} />
      <p class="status-line"><StatusBadge status={product.status} /> <span class="muted small">{product.status === 'archived' ? "Can't be bought. Members who have it keep it." : product.status === 'draft' ? "Can't be bought yet." : 'On sale.'}</span></p>
      {error && <Notice tone="error">{error}</Notice>}
      <Tabs label={product.name} tabs={[
        ['details', 'Details', () => <Details key={product.id} product={product} onSaved={reload} />],
        ['prices', 'Prices', () => <Prices product={product} reload={reload} />],
        ['opens', 'What it opens', () => <Opens product={product} />],
        ['bonuses', 'Bonuses', () => <Pack product={product} />],
      ]} />
    </>
  );
}

function Details({ product, onSaved }: { product: Product; onSaved: () => void }) {
  const [v, setV] = useState({ name: product.name, type: product.type, slug: product.slug, summary: product.summary, description: product.description, image_url: product.image_url,
    maker_url: product.maker_url, max_downloads: product.max_downloads, download_days: product.download_days,
    credits: product.credits, credits_unlimited: product.credits_unlimited, credit_kind: product.credit_kind });
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api(`/products/${product.id}`, 'PATCH', { ...v, max_downloads: v.max_downloads ?? 0, download_days: v.download_days ?? 0, credits: v.credits ?? 0, credit_kind: v.credit_kind || 'class' }); setSaved(true); onSaved(); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <div class="form-grid">
        <Field label="Name" value={v.name} onValue={(name) => set({ name })} required />
        <Select label="What it is" value={v.type} onValue={(type) => set({ type: type as ProductType })} options={TYPES} />
        <Field label="One line about it" value={v.summary} onValue={(summary) => set({ summary })} />
        <Field label="Web address name" value={v.slug} onValue={(slug) => set({ slug })} required />
        <Field label="Picture address" type="url" value={v.image_url} onValue={(image_url) => set({ image_url })} placeholder="https://…" />
        <TextArea label="Description" rows={2} value={v.description} onValue={(description) => set({ description })} placeholder="Markdown works." />
      </div>
      <h3>For booking</h3>
      <CreditFields credits={v.credits} unlimited={v.credits_unlimited} kind={v.credit_kind} onChange={(c) => set(c)} />
      <div class="columns"><details><summary>Made to order</summary>
        <Field label="Address of the app that makes it" type="url" value={v.maker_url} onValue={(maker_url) => set({ maker_url })} hint="It's sent each order, and delivers the finished file. Leave blank for ordinary products." />
      </details>
      <details><summary>Download limits</summary><div class="form-grid">
        <Field label="Times each file can be downloaded" type="number" placeholder="No limit" value={String(v.max_downloads ?? '')} onValue={(n) => set({ max_downloads: n ? Number(n) : null })} />
        <Field label="Days after getting it" type="number" placeholder="No limit" value={String(v.download_days ?? '')} onValue={(n) => set({ download_days: n ? Number(n) : null })} />
      </div></details></div>
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}

const KINDS: Array<[PriceKind, string]> = [['one_off', 'One payment'], ['recurring', 'Every month or year'], ['plan', 'Payment plan'], ['free', 'Free']];

function Prices({ product, reload }: { product: Product; reload: () => void }) {
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stop = async (p: Price) => {
    if (!(await ask(`Stop selling at ${describePrice(p)}?`, 'Stop selling', 'People who already pay it keep their access.'))) return;
    setError(null);
    api(`/prices/${p.id}`, 'DELETE').then(reload).catch((e) => setError(describe(e)));
  };
  const prices = product.prices.filter((p) => p.active);
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>Prices</h2><Button variant="primary" onClick={() => setAdding(true)}>Add a price</Button></div>
      {error && <Notice tone="error">{error}</Notice>}
      {prices.length === 0 && <p class="muted">No prices yet. You can still give it to members yourself.</p>}
      {prices.length > 0 && <ul class="plain-list">{prices.map((p) => (
        <li key={p.id}><span><strong>{describePrice(p)}</strong>{p.label && <> <span class="muted small">{p.label}</span></>}<PriceExtras product={product} price={p} /></span>
          <Button variant="danger" onClick={() => void stop(p)}>Stop</Button></li>
      ))}</ul>}
      {adding && <NewPrice productId={product.id} onClose={() => setAdding(false)} onDone={() => { setAdding(false); reload(); }} />}
    </section>
  );
}

/** The link that sells at a price. */
function PriceExtras({ product, price }: { product: Product; price: Price }) {
  const [portal] = useLoad(() => api<{ url: string }>('/settings/portal'));
  if (product.status !== 'live' || portal.state !== 'ready') return null;
  return <div class="small"><CopyText text={`${portal.data.url}/buy/${product.slug}${product.prices.filter((p) => p.active).length > 1 ? `?price=${price.id}` : ''}`} /></div>;
}

function NewPrice({ productId, onDone, onClose }: { productId: string; onDone: () => void; onClose: () => void }) {
  const [kind, setKind] = useState<PriceKind>('one_off');
  const [amount, setAmount] = useState('');
  const [code, setCurrency] = useState(currency());
  const [interval, setInterval] = useState('month');
  const [days, setDays] = useState('');
  const [trial, setTrial] = useState('');
  const [payments, setPayments] = useState('3');
  const [label, setLabel] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api(`/products/${productId}/prices`, 'POST', {
      kind, label, currency: code, amount: kind === 'free' ? 0 : Math.round(Number(amount) * (code.toUpperCase() === 'JPY' ? 1 : 100)),
      ...(kind === 'recurring' || kind === 'plan' ? { interval } : {}),
      ...(kind === 'recurring' && trial ? { trial_days: Number(trial) } : {}),
      ...(kind === 'plan' ? { payments: Number(payments) } : {}),
      ...((kind === 'free' || kind === 'one_off') && days ? { access_days: Number(days) } : {}),
    });
    onDone();
  });
  return (
    <FormBox title="Add a price" action="Add price" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <div class="form-grid">
        <Select label="How it's paid" value={kind} onValue={(v) => setKind(v as PriceKind)} options={KINDS} />
        {kind !== 'free' && <Field label={kind === 'plan' ? 'Each payment' : 'Amount'} type="number" min={0} step="any" value={amount} onValue={setAmount} required placeholder="49.00" />}
        {kind !== 'free' && <Field label="Currency" value={code} onValue={setCurrency} required />}
        {(kind === 'recurring' || kind === 'plan') && <Select label="Paid" value={interval} onValue={setInterval} options={[['month', 'Each month'], ['year', 'Each year']]} />}
        {kind === 'recurring' && <Field label="Free trial, in days" type="number" min={0} value={trial} onValue={setTrial} placeholder="None" />}
        {kind === 'plan' && <Field label="Number of payments" type="number" min={2} value={payments} onValue={setPayments} required />}
        {(kind === 'free' || kind === 'one_off') && <Field label="Access lasts, in days" type="number" min={1} value={days} onValue={setDays} placeholder="For good" />}
        <Field label="Note (only you see it)" value={label} onValue={setLabel} />
      </div>
    </FormBox>
  );
}
