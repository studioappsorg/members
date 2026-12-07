/** Members: the list, and one member with everything they have access to. */

import { useState } from 'preact/hooks';
import { formatDay } from '../accountSettings';
import { api, apiUrl, type Certificate, type Customer, type CustomerDetail, type Delivery, type Holding, type Order, type Product } from '../api';
import { useTitle } from '../hooks';
import { OrderList } from '../orders';
import { Link, navigate } from '../router';
import { Tabs } from '../tabs';
import { Button, Checkbox, count, describe, EmptyState, Field, formatDate, Loading, type Loaded, Notice, PageHeader, Select, TextArea, useDebounced, useLoad, usePaged, useSubmit } from '../ui';

function useProducts(): Product[] {
  const [result] = useLoad(() => api<{ data: Product[] }>('/products'));
  return result.state === 'ready' ? result.data.data : [];
}

export function Customers() {
  useTitle('Members');
  const products = useProducts();
  const [q, setQ] = useState('');
  const [product, setProduct] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const [adding, setAdding] = useState(false);
  const term = useDebounced(q);
  const list = usePaged<Customer>(`/members?q=${encodeURIComponent(term)}&product=${product}`);
  const all = list.items.length > 0 && list.items.every((m) => chosen.includes(m.id));
  return (
    <>
      <PageHeader title="Members" intro="Your customers, and what each can open." actions={<><Link href="/members/import" class="btn">Import</Link><Button variant="primary" onClick={() => setAdding(!adding)}>Add a member</Button></>} />
      {adding && <NewMember onCancel={() => setAdding(false)} />}
      <div class="toolbar">
        <input class="search" type="search" placeholder="Find by name or email" aria-label="Find a member" value={q} onInput={(e) => setQ(e.currentTarget.value)} />
        <select aria-label="Product" value={product} onChange={(e) => setProduct(e.currentTarget.value)}>
          <option value="">Any product</option>{products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>
      {chosen.length > 0 && <Bulk ids={chosen} products={products} onDone={() => { setChosen([]); list.reload(); }} />}
      {list.state === 'error' && <Notice tone="error">{list.error}</Notice>}
      {list.state === 'ready' && (list.items.length === 0 ? (
        <EmptyState title={term || product ? 'No matches' : 'No members yet'}><p>{!term && !product && 'People appear here when they buy something, or you can add them.'}</p></EmptyState>
      ) : (
        <table class="table">
          <thead><tr><th><label><input type="checkbox" aria-label="Choose all" checked={all} onChange={() => setChosen(all ? [] : list.items.map((m) => m.id))} /> Member</label></th><th>Has</th><th>Joined</th><th>Last seen</th></tr></thead>
          <tbody>{list.items.map((m) => (
            <tr key={m.id}>
              <td><input type="checkbox" aria-label={`Choose ${m.email}`} checked={chosen.includes(m.id)}
                         onChange={(e) => setChosen(e.currentTarget.checked ? [...chosen, m.id] : chosen.filter((x) => x !== m.id))} />{' '}
                <Link href={`/members/${m.id}`} class="row-link"><strong>{m.name || m.email}</strong></Link>{m.name && <div class="muted small">{m.email}</div>}</td>
              <td class="small">{m.products?.join(', ') || <span class="muted">Nothing</span>}</td>
              <td class="muted small">{formatDate(m.created_at)}</td><td class="muted small">{formatDate(m.last_seen_at)}</td>
            </tr>
          ))}</tbody>
        </table>
      ))}
      {list.hasMore && <div class="more"><Button busy={list.loadingMore} onClick={list.more}>Show more</Button></div>}
    </>
  );
}

function NewMember({ onCancel }: { onCancel: () => void }) {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    navigate(`/members/${(await api<Customer>('/members', 'POST', { email, name })).id}`);
  });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>New member</h2>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="form-grid"><Field label="Email" type="email" value={email} onValue={setEmail} required /><Field label="Name" value={name} onValue={setName} /></div>
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Add</Button><Button onClick={onCancel}>Cancel</Button></div>
    </form>
  );
}

function Bulk({ ids, products, onDone }: { ids: string[]; products: Product[]; onDone: () => void }) {
  const [product, setProduct] = useState('');
  const [action, setAction] = useState('give');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api('/members/bulk-access', 'POST', { member_ids: ids, product_id: product, action });
    onDone();
  });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>{count(ids.length, 'member')} chosen</h2>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="inline-form">
        <Select label="Do this" value={action} onValue={setAction} options={[['give', 'Give access'], ['disable', 'Switch access off'], ['enable', 'Switch access on']]} />
        <Select label="To" value={product} onValue={setProduct} options={[['', 'Choose a product'], ...products.map((p): [string, string] => [p.id, p.name])]} />
        <Button type="submit" variant="primary" busy={busy} disabled={!product}>Go</Button>
      </div>
    </form>
  );
}

export function CustomerPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<CustomerDetail>(`/members/${id}`), [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <Body m={result.data} reload={reload} />}</Loading>;
}

function Body({ m, reload }: { m: CustomerDetail; reload: () => void }) {
  useTitle(m.name || m.email);
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const act = (work: () => Promise<unknown>, done = '') => {
    setMessage(null);
    work().then(() => { if (done) setMessage({ tone: 'success', text: done }); reload(); }).catch((e) => setMessage({ tone: 'error', text: describe(e) }));
  };
  const view = async () => {
    const tab = window.open('', '_blank');
    const { url } = await api<{ url: string }>(`/members/${m.id}/view-as`, 'POST');
    if (tab) tab.location.href = url; else location.href = url;
  };
  return (
    <>
      <p class="crumbs"><Link href="/members">← Members</Link></p>
      <PageHeader title={m.name || m.email} intro={m.name ? m.email : undefined} actions={<>
        <Button onClick={() => act(() => api(`/members/${m.id}/send-link`, 'POST'), `Sent a sign-in link to ${m.email}.`)}>Email a sign-in link</Button>
        <Button onClick={() => void view()}>View as member</Button>
      </>} />
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <Tabs label={m.name || m.email} tabs={[
        ['access', 'Access', () => <div class="columns">
          <section class="card form-card">
            <h2>Access</h2>
            {m.access.length === 0 && <p class="muted">Nothing yet.</p>}
            <ul class="plain-list">{m.access.map((h) => <Row key={h.product_id} h={h} m={m} act={act} />)}</ul>
          </section>
          <Give m={m} reload={reload} />
        </div>],
        ['details', 'Details', () => <Details key={m.id} m={m} onSaved={reload} />],
        ['payments', 'Payments', () => <Payments m={m} reload={reload} />],
        ['certificates', 'Certificates', () => <Certificates m={m} />],
        ['reports', 'Reports', () => <Reports m={m} />],
        ['history', 'History', () => <section class="card">
          <h2 class="card__title">History</h2>
          {m.history.length === 0 && <p class="muted">Nothing yet.</p>}
          <ul class="plain-list history">{m.history.map((h) => (
            <li key={h.id}><span><strong>{h.product}</strong> {h.action}{h.detail && <span class="muted"> ({h.detail})</span>}<div class="muted small">{h.by_name} · {formatDate(h.at)}</div></span></li>
          ))}</ul>
        </section>],
        ['data', 'Their data', () => <section class="card form-card">
          <h2>Their data</h2>
          <p class="muted">Deleting a member ends their access, progress and files for good. Their payments stay in your records without their name.</p>
          <div class="actions">
            <a class="btn" href={apiUrl(`/members/${m.id}/export`)} download={`${m.email}.json`}>Download their data</a>
            <Button variant="danger" onClick={() => { if (confirm(`Delete ${m.name || m.email}? Their access, progress and files go for good, and Stripe stops charging them. Their payments stay in your records without their name.`)) void api(`/members/${m.id}`, 'DELETE').then(() => navigate('/members')).catch((e) => setMessage({ tone: 'error', text: describe(e) })); }}>Delete this member</Button>
          </div>
        </section>],
      ]} />
    </>
  );
}

const STATES = { active: ['On', 'green'], disabled: ['Off', 'red'], ended: ['Ended', 'grey'], upcoming: ['Starts later', 'amber'] } as const;

function Row({ h, m, act }: { h: Holding; m: CustomerDetail; act: (work: () => Promise<unknown>, done?: string) => void }) {
  const [open, setOpen] = useState(false);
  const [ends, setEnds] = useState('');
  const [note, setNote] = useState('');
  const change = (body: Record<string, unknown>) => act(() => api(`/members/${m.id}/access/${h.product_id}`, 'PATCH', { note, ...body }).then(() => { setOpen(false); setNote(''); }));
  const [label, colour] = STATES[h.state];
  const toggle = () => {
    const off = h.state !== 'disabled';
    const billing = off && h.billing === 'charging' && confirm('Stripe is still charging for this. Stop the charges too?');
    const both = h.brings?.length ? confirm(`${h.brings.join(' and ')} came with it. Switch that ${off ? 'off' : 'on'} too?`) : false;
    change({ enabled: !off, with_included: both, ...(billing ? { cancel_billing: true } : {}) });
  };
  return (
    <li style={{ flexWrap: 'wrap' }}>
      <span><strong>{h.name}</strong> <span class={`badge badge--${colour}`}>{label}</span>
        <div class="muted small">{h.permanent ? 'For good' : `${h.state === 'ended' ? 'Ended' : 'Until'} ${formatDay(new Date(h.ends_at!))}`} · {h.source}{h.included_with && `, with ${h.included_with}`}{h.note && ` · ${h.note}`}</div></span>
      <span class="row-actions">
        {h.state !== 'ended' && <Button onClick={toggle}>{h.state === 'disabled' ? 'Switch on' : 'Switch off'}</Button>}
        <Button onClick={() => setOpen(!open)}>More</Button>
      </span>
      {open && (
        <div class="inset" style={{ flexBasis: '100%' }}>
          <div class="form-grid">
            <label class="field"><span>Last day</span><input type="date" value={ends} onInput={(e) => setEnds(e.currentTarget.value)} /></label>
            <Field label="Why (kept in the history)" id={`note-${h.product_id}`} value={note} onValue={setNote} />
          </div>
          <div class="row-actions">
            <Button disabled={!ends} onClick={() => change({ ends_on: ends })}>Change the last day</Button>
            {!h.permanent && <Button onClick={() => change({ permanent: true })}>Make it permanent</Button>}
            <Button variant="danger" onClick={() => confirm(`Remove ${h.name}?`) && change({ remove: true })}>Remove access</Button>
          </div>
        </div>
      )}
    </li>
  );
}

function Give({ m, reload }: { m: CustomerDetail; reload: () => void }) {
  const products = useProducts();
  const [product, setProduct] = useState('');
  const [limited, setLimited] = useState(false);
  const [ends, setEnds] = useState('');
  const [note, setNote] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api(`/members/${m.id}/access`, 'POST', { product_id: product, note, ...(limited && ends ? { ends_on: ends } : {}) });
    setProduct(''); setNote(''); setEnds(''); setLimited(false);
    reload();
  });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Give access</h2>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="form-grid">
        <Select label="Give access to" value={product} onValue={setProduct} options={[['', 'Choose a product'], ...products.map((p): [string, string] => [p.id, p.name])]} />
        <Field label="Why (kept in the history)" value={note} onValue={setNote} />
      </div>
      <Checkbox label="Only until a date" checked={limited} onChecked={setLimited} />
      {limited && <label class="field"><span>Last day</span><input type="date" required value={ends} onInput={(e) => setEnds(e.currentTarget.value)} /></label>}
      <div><Button type="submit" variant="primary" busy={busy} disabled={!product}>Give access</Button></div>
    </form>
  );
}

function Details({ m, onSaved }: { m: CustomerDetail; onSaved: () => void }) {
  const [v, setV] = useState({ name: m.name, email: m.email, notes: m.notes });
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api(`/members/${m.id}`, 'PATCH', v); setSaved(true); onSaved(); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>Details</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <Field label="Name" value={v.name} onValue={(name) => set({ name })} />
      <Field label="Email" type="email" value={v.email} onValue={(email) => set({ email })} required />
      <TextArea label="Notes (only staff see these)" value={v.notes} onValue={(notes) => set({ notes })} />
      <p class="muted small">Joined {formatDate(m.created_at)}. {m.last_seen_at ? `Last here ${formatDate(m.last_seen_at)}.` : 'Never signed in.'}{m.timezone && ` Time zone: ${m.timezone.replace(/_/g, ' ')}.`}</p>
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}

function Payments({ m, reload }: { m: CustomerDetail; reload: () => void }) {
  const [result, again] = useLoad(() => api<{ data: Order[] }>(`/orders?member=${m.id}&limit=100`), [m.id]);
  return <section class="card"><h2 class="card__title">Payments</h2><Loading result={result}>{() => result.state === 'ready' && <OrderList orders={result.data.data} reload={() => { again(); reload(); }} />}</Loading></section>;
}

function None({ result, title }: { result: Loaded<unknown>; title: string }) {
  return <section class="card"><h2 class="card__title">{title}</h2><Loading result={result}>{() => <p class="muted">None yet.</p>}</Loading></section>;
}

function Certificates({ m }: { m: CustomerDetail }) {
  const [result, reload] = useLoad(() => api<{ data: Certificate[] }>(`/certificates?member=${m.id}`), [m.id]);
  if (result.state !== 'ready' || result.data.data.length === 0) return <None result={result} title="Certificates" />;
  const change = (c: Certificate, body: Record<string, unknown>) => { void api(`/certificates/${c.id}`, 'PATCH', body).then(reload); };
  return (
    <section class="card"><h2 class="card__title">Certificates</h2><ul class="plain-list">{result.data.data.map((c) => (
      <li key={c.id}><span><strong>{c.course}</strong>{c.revoked_at && <span class="badge badge--red">Revoked</span>}<div class="muted small">{c.name} · {formatDate(c.issued_at)} · {c.id}</div></span>
        <span class="row-actions">
          <Button onClick={() => { const name = prompt('The name on it:', c.name); if (name) change(c, { name }); }}>Rename</Button>
          {c.revoked_at ? <Button onClick={() => change(c, { revoked: false })}>Restore</Button>
            : <Button variant="danger" onClick={() => { const reason = prompt('Why? (only staff see this)'); if (reason !== null) change(c, { revoked: true, reason }); }}>Revoke</Button>}
        </span></li>
    ))}</ul></section>
  );
}

function Reports({ m }: { m: CustomerDetail }) {
  const [result] = useLoad(() => api<{ data: Delivery[] }>(`/deliveries?member=${m.id}`), [m.id]);
  if (result.state !== 'ready' || result.data.data.length === 0) return <None result={result} title="Made for them" />;
  return <section class="card"><h2 class="card__title">Made for them</h2><ul class="plain-list">{result.data.data.map((d) => (
    <li key={d.id}><span>{d.title}<div class="muted small">Order {d.order_ref} · {formatDate(d.created_at)}</div></span><span class="muted small">{d.asked_at ? 'Waiting for a new copy' : d.gone_at ? 'Copy deleted' : 'In their library'}</span></li>
  ))}</ul></section>;
}
