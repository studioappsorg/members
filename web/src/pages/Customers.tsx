/** Members: the list, and one member with everything they have access to. */

import { Pages, ServerPages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { formatDay } from '../accountSettings';
import { api, apiUrl, type Certificate, type Customer, type CustomerDetail, type Delivery, type Holding, type Order, type Product } from '../api';
import { ask, askFor, FormBox } from '../box';
import { useTitle } from '../hooks';
import { OrderList } from '../orders';
import { Link, navigate, rowLink } from '../router';
import { Tabs } from '../tabs';
import { MemberCredits } from '../credits';
import { Button, Checkbox, count, describe, EmptyState, Field, formatDate, Loading, type Loaded, Notice, PageHeader, Select, TextArea, useDebounced, useLoad, useSubmit } from '../ui';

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
  const [box, setBox] = useState<'add' | 'access' | null>(null);
  const [again, setAgain] = useState(0);
  const term = useDebounced(q);
  const of = `/members?q=${encodeURIComponent(term)}&product=${product}`;
  return (
    <>
      <PageHeader title="Members" intro="Your customers, and what each can open." actions={<><Link href="/members/import" class="btn">Import</Link><Button variant="primary" onClick={() => setBox('add')}>Add a member</Button></>} />
      <div class="toolbar">
        <input class="search" type="search" placeholder="Find by name or email" aria-label="Find a member" value={q} onInput={(e) => setQ(e.currentTarget.value)} />
        <select aria-label="Product" value={product} onChange={(e) => setProduct(e.currentTarget.value)}>
          <option value="">Any product</option>{products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        {chosen.length > 0 && <><Button variant="primary" onClick={() => setBox('access')}>Change access for {chosen.length}</Button><Button onClick={() => setChosen([])}>Untick all</Button></>}
      </div>
      <ServerPages<Customer> of={of} again={again} row={58} problem={describe}
                             load={(limit, offset) => api(`${of}&limit=${limit}&offset=${offset}`)}
                             empty={<EmptyState title={term || product ? 'No matches' : 'No members yet'}>{!term && !product && <p>People appear here when they buy something, or you can add them.</p>}</EmptyState>}>
        {(shown) => {
          const all = shown.every((m) => chosen.includes(m.id));
          const ids = shown.map((m) => m.id);
          return (
            <table class="table members-table">
              <thead><tr><th class="table__tick"><input type="checkbox" aria-label="Choose everyone on this page" checked={all} onChange={() => setChosen(all ? chosen.filter((x) => !ids.includes(x)) : [...new Set([...chosen, ...ids])])} /></th><th>Member</th><th>Has</th><th>Joined</th><th>Last seen</th></tr></thead>
              <tbody>{shown.map((m) => (
                <tr key={m.id} {...rowLink(`/members/${m.id}`)}>
                  <td class="table__tick"><input type="checkbox" aria-label={`Choose ${m.email}`} checked={chosen.includes(m.id)}
                             onChange={(e) => setChosen(e.currentTarget.checked ? [...chosen, m.id] : chosen.filter((x) => x !== m.id))} /></td>
                  <td><Link href={`/members/${m.id}`} class="row-link one-line"><strong>{m.name || m.email}</strong></Link><span class="muted small one-line">{m.name ? m.email : '\u00a0'}</span></td>
                  <td class="small"><span class="one-line">{m.products?.join(', ') || <span class="muted">Nothing</span>}</span></td>
                  <td class="muted small">{formatDay(new Date(m.created_at))}</td><td class="muted small">{m.last_seen_at ? formatDay(new Date(m.last_seen_at)) : 'Never'}</td>
                </tr>
              ))}</tbody>
            </table>
          );
        }}
      </ServerPages>
      {box === 'add' && <NewMember onClose={() => setBox(null)} />}
      {box === 'access' && <Bulk ids={chosen} products={products} onClose={() => setBox(null)} onDone={() => { setBox(null); setChosen([]); setAgain(again + 1); }} />}
    </>
  );
}

function NewMember({ onClose }: { onClose: () => void }) {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    navigate(`/members/${(await api<Customer>('/members', 'POST', { email, name })).id}`);
  });
  return (
    <FormBox title="Add a member" intro="Next you can choose what they get." action="Add" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="Email" type="email" value={email} onValue={setEmail} required />
      <Field label="Name" value={name} onValue={setName} />
    </FormBox>
  );
}

function Bulk({ ids, products, onDone, onClose }: { ids: string[]; products: Product[]; onDone: () => void; onClose: () => void }) {
  const [product, setProduct] = useState('');
  const [action, setAction] = useState('give');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api('/members/bulk-access', 'POST', { member_ids: ids, product_id: product, action });
    onDone();
  });
  return (
    <FormBox title={`Change access for ${count(ids.length, 'member')}`} action="Do it" busy={busy} disabled={!product} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Select label="Do this" value={action} onValue={setAction} options={[['give', 'Give access'], ['disable', 'Switch access off'], ['enable', 'Switch access on']]} />
      <Select label="To" value={product} onValue={setProduct} options={[['', 'Choose a product'], ...products.map((p): [string, string] => [p.id, p.name])]} />
    </FormBox>
  );
}

export function CustomerPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<CustomerDetail>(`/members/${id}`), [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <Body m={result.data} reload={reload} />}</Loading>;
}

function Body({ m, reload }: { m: CustomerDetail; reload: () => void }) {
  useTitle(m.name || m.email);
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const failed = (e: unknown) => setMessage({ tone: 'error', text: describe(e) });
  const act = (work: () => Promise<unknown>, done = '') => {
    setMessage(null);
    work().then(() => { if (done) setMessage({ tone: 'success', text: done }); reload(); }).catch(failed);
  };
  const view = async () => {
    const tab = window.open('', '_blank');
    try {
      const { url } = await api<{ url: string }>(`/members/${m.id}/view-as`, 'POST');
      if (tab) tab.location.href = url; else location.href = url;
    } catch (e) {
      tab?.close();
      failed(e);
    }
  };
  const remove = async () => {
    if (!(await ask(`Delete ${m.name || m.email}?`, 'Delete them', 'Their access, progress and files go for good, and Stripe stops charging them. Their payments stay in your records without their name.'))) return;
    api(`/members/${m.id}`, 'DELETE').then(() => navigate('/members')).catch(failed);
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
        ['access', 'Access', () => <Access m={m} reload={reload} act={act} />],
        ['credits', 'Credits', () => <MemberCredits memberId={m.id} />],
        ['details', 'Details', () => <Details key={m.id} m={m} onSaved={reload} />],
        ['payments', 'Payments', () => <Payments m={m} reload={reload} />],
        ['certificates', 'Certificates', () => <Certificates m={m} />],
        ['reports', 'Reports', () => <Reports m={m} />],
        ['history', 'History', () => <section class="card">
          <h2 class="card__title">History</h2>
          {m.history.length === 0 && <p class="muted">Nothing yet.</p>}
          <Pages items={m.history} row={58} head={0}>{(shown) => <ul class="plain-list history">{shown.map((h) => (
            <li key={h.id}><span><strong>{h.product}</strong> {h.action}{h.detail && <span class="muted"> ({h.detail})</span>}<div class="muted small">{h.by_name} · {formatDate(h.at)}</div></span></li>
          ))}</ul>}</Pages>
        </section>],
        ['data', 'Their data', () => <section class="card form-card">
          <h2>Their data</h2>
          <p class="muted">Deleting a member ends their access, progress and files for good. Their payments stay in your records without their name.</p>
          <div class="actions">
            <a class="btn" href={apiUrl(`/members/${m.id}/export`)} download={`${m.email}.json`}>Download their data</a>
            <Button variant="danger" onClick={() => void remove()}>Delete this member</Button>
          </div>
        </section>],
      ]} />
    </>
  );
}

const STATES = { active: ['On', 'green'], disabled: ['Off', 'red'], ended: ['Ended', 'grey'], upcoming: ['Starts later', 'amber'] } as const;

type Change = (h: Holding, body: Record<string, unknown>) => Promise<void>;

function Access({ m, reload, act }: { m: CustomerDetail; reload: () => void; act: (work: () => Promise<unknown>) => void }) {
  const [giving, setGiving] = useState(false);
  const [box, setBox] = useState<{ h: Holding; what: 'switch' | 'change' } | null>(null);
  const change: Change = async (h, body) => {
    await api(`/members/${m.id}/access/${h.product_id}`, 'PATCH', body);
    setBox(null);
    reload();
  };
  // Switching something off can matter to more than this: ask, then.
  const toggle = (h: Holding) => {
    const off = h.state !== 'disabled';
    if ((off && h.billing === 'charging') || h.brings?.length) setBox({ h, what: 'switch' });
    else act(() => change(h, { enabled: !off }));
  };
  return (
    <section class="card form-card">
      <div class="card__titlebar"><h2>What they can open</h2><Button variant="primary" onClick={() => setGiving(true)}>Give access</Button></div>
      {m.access.length === 0 && <p class="muted">Nothing yet.</p>}
      <Pages items={m.access} row={58} head={0}>{(shown) => <ul class="plain-list">{shown.map((h) => {
        const [label, colour] = STATES[h.state];
        return (
          <li key={h.product_id}>
            <span><strong>{h.name}</strong> <span class={`badge badge--${colour}`}>{label}</span>
              <div class="muted small">{h.permanent ? 'For good' : `${h.state === 'ended' ? 'Ended' : 'Until'} ${formatDay(new Date(h.ends_at!))}`} · {h.source}{h.included_with && `, with ${h.included_with}`}{h.note && ` · ${h.note}`}</div></span>
            <span class="row-actions">
              {h.state !== 'ended' && <Button onClick={() => toggle(h)}>{h.state === 'disabled' ? 'Switch on' : 'Switch off'}</Button>}
              <Button onClick={() => setBox({ h, what: 'change' })}>Change</Button>
            </span>
          </li>
        );
      })}</ul>}</Pages>
      {giving && <Give m={m} onClose={() => setGiving(false)} onDone={() => { setGiving(false); reload(); }} />}
      {box?.what === 'switch' && <Switch h={box.h} change={change} onClose={() => setBox(null)} />}
      {box?.what === 'change' && <ChangeAccess h={box.h} change={change} onClose={() => setBox(null)} />}
    </section>
  );
}

function Switch({ h, change, onClose }: { h: Holding; change: Change; onClose: () => void }) {
  const off = h.state !== 'disabled';
  const charging = off && h.billing === 'charging';
  const [stop, setStop] = useState(true);
  const [both, setBoth] = useState(false);
  const { busy, error, onSubmit } = useSubmit(() => change(h, { enabled: !off, with_included: both, ...(charging && stop ? { cancel_billing: true } : {}) }));
  return (
    <FormBox title={`Switch ${off ? 'off' : 'on'} ${h.name}?`} action={off ? 'Switch off' : 'Switch on'} busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      {charging && <Checkbox label="Stop Stripe charging for it" checked={stop} onChecked={setStop} hint="They pay for this now. Untick to keep charging them." />}
      {h.brings?.length ? <Checkbox label={`Switch ${off ? 'off' : 'on'} ${h.brings.join(' and ')} too`} checked={both} onChecked={setBoth} hint="It came with it." /> : null}
    </FormBox>
  );
}

function ChangeAccess({ h, change, onClose }: { h: Holding; change: Change; onClose: () => void }) {
  const [how, setHow] = useState(h.permanent ? 'good' : 'until');
  const [ends, setEnds] = useState('');
  const [note, setNote] = useState('');
  const { busy, error, onSubmit } = useSubmit(() => change(h, { note, ...(how === 'good' ? { permanent: true } : { ends_on: ends }) }));
  const remove = useSubmit(async () => { if (await ask(`Remove ${h.name}?`, 'Remove it', 'They can’t open it any more.')) await change(h, { note, remove: true }); });
  return (
    <FormBox title={h.name} intro="How long they have it." action="Save" busy={busy} disabled={how === 'good' ? h.permanent : !ends} error={error ?? remove.error} onSubmit={onSubmit} onClose={onClose}
             extra={<Button variant="danger" busy={remove.busy} onClick={() => remove.onSubmit(new Event('submit'))}>Remove access</Button>}>
      <div class="form-grid">
        <Select label="They have it" value={how} onValue={setHow} options={[['good', 'For good'], ['until', 'Until a date']]} />
        {how === 'until' ? <label class="field"><span>Last day</span><input type="date" required value={ends} onInput={(e) => setEnds(e.currentTarget.value)} /></label> : <span />}
      </div>
      <Field label="Why (kept in the history)" value={note} onValue={setNote} />
    </FormBox>
  );
}

function Give({ m, onDone, onClose }: { m: CustomerDetail; onDone: () => void; onClose: () => void }) {
  const products = useProducts();
  const [product, setProduct] = useState('');
  const [limited, setLimited] = useState(false);
  const [ends, setEnds] = useState('');
  const [note, setNote] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api(`/members/${m.id}/access`, 'POST', { product_id: product, note, ...(limited && ends ? { ends_on: ends } : {}) });
    onDone();
  });
  return (
    <FormBox title="Give access" action="Give access" busy={busy} disabled={!product} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Select label="To" value={product} onValue={setProduct} options={[['', 'Choose a product'], ...products.map((p): [string, string] => [p.id, p.name])]} />
      <Checkbox label="Only until a date" checked={limited} onChecked={setLimited} />
      {limited && <label class="field"><span>Last day</span><input type="date" required value={ends} onInput={(e) => setEnds(e.currentTarget.value)} /></label>}
      <Field label="Why (kept in the history)" value={note} onValue={setNote} />
    </FormBox>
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
  const [error, setError] = useState<string | null>(null);
  if (result.state !== 'ready' || result.data.data.length === 0) return <None result={result} title="Certificates" />;
  const change = (c: Certificate, body: Record<string, unknown>) => { setError(null); api(`/certificates/${c.id}`, 'PATCH', body).then(reload).catch((e) => setError(describe(e))); };
  const rename = async (c: Certificate) => { const name = await askFor({ title: 'Rename this certificate', label: 'The name on it', yes: 'Rename', value: c.name }); if (name) change(c, { name }); };
  const revoke = async (c: Certificate) => { const reason = await askFor({ title: `Revoke ${c.course}?`, intro: 'Its check page will say it no longer counts.', label: 'Why (only staff see this)', yes: 'Revoke', optional: true }); if (reason !== null) change(c, { revoked: true, reason }); };
  return (
    <section class="card"><h2 class="card__title">Certificates</h2>{error && <Notice tone="error">{error}</Notice>}<ul class="plain-list">{result.data.data.map((c) => (
      <li key={c.id}><span><strong>{c.course}</strong>{c.revoked_at && <span class="badge badge--red">Revoked</span>}<div class="muted small">{c.name} · {formatDate(c.issued_at)} · {c.id}</div></span>
        <span class="row-actions">
          <Button onClick={() => void rename(c)}>Rename</Button>
          {c.revoked_at ? <Button onClick={() => change(c, { revoked: false })}>Restore</Button> : <Button variant="danger" onClick={() => void revoke(c)}>Revoke</Button>}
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
