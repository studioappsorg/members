/**
 * Members ·
 * web/src/pages/Welcome.tsx
 *
 * The first steps, straight after setting up and again from Help: a product, what it opens,
 * making it live with its link, and payments. Each step is done here; nothing changes until a
 * button is pressed, so running them again is safe.
 *
 * Copyright (c) 2026 Gavin Melhuish
 * MIT License; see LICENSE in the project root.
 * SPDX-License-Identifier: MIT
 */

import type { ComponentChildren } from 'preact';
import { useState } from 'preact/hooks';
import { currency } from '../accountSettings';
import { api, type DashboardInfo, type FileInfo, type Product, type ProductType } from '../api';
import { Link, navigate } from '../router';
import { useIsOwner } from '../session';
import { uploadFile } from '../upload';
import { Button, CopyText, Field, Notice, PageHeader, Select, UserError, useLoad, useSubmit } from '../ui';
import { TYPES } from './Products';

type Paid = 'free' | 'one_off' | 'recurring';

export function Welcome() {
  const owner = useIsOwner();
  const [step, setStep] = useState(1);
  const [product, setProduct] = useState<Product | null>(null);
  const [paid, setPaid] = useState<Paid>('one_off');
  const last = owner ? 4 : 3;
  return (
    <>
      <PageHeader title="Let's get you selling" intro="A few quick steps. You can change everything later, and skip anything you've done." />
      <ol class="steps">
        <Step n={1} at={step} title="Your first product" done={step > 1}>
          <FirstProduct onDone={(p, how) => { setProduct(p); setPaid(how); setStep(2); }} onSkip={() => setStep(last + 1)} />
        </Step>
        <Step n={2} at={step} title="What people get" done={step > 2}>
          {product && <WhatItOpens product={product} onDone={() => setStep(3)} />}
        </Step>
        <Step n={3} at={step} title="Make it live, and share its link" done={step > 3}>
          {product && <GoLive product={product} onDone={() => setStep(owner && paid !== 'free' ? 4 : last + 1)} />}
        </Step>
        {owner && (
          <Step n={4} at={step} title="Take payments" done={step > 4}>
            <Payments onDone={() => setStep(5)} />
          </Step>
        )}
      </ol>
      {step > last && (
        <div class="welcome__done">
          <Notice tone="success">You're set. Products, content and members are all at the top.</Notice>
          <div class="actions"><Link href="/dashboard" class="btn btn--primary">Go to the dashboard</Link></div>
        </div>
      )}
    </>
  );
}

function Step({ n, at, title, done, children }: { n: number; at: number; title: string; done: boolean; children: ComponentChildren }) {
  const open = n === at;
  return (
    <li class={`step${open ? ' is-open' : ''}${done ? ' is-done' : ''}`}>
      <div class="step__head"><span class="step__mark">{done ? '✓' : n}</span><strong>{title}</strong></div>
      {open && <div class="step__body">{children}</div>}
    </li>
  );
}

const PAID: Array<[Paid, string]> = [['one_off', 'One payment'], ['recurring', 'Every month'], ['free', 'Free']];

function FirstProduct({ onDone, onSkip }: { onDone: (p: Product, paid: Paid) => void; onSkip: () => void }) {
  const [name, setName] = useState('');
  const [type, setType] = useState<ProductType>('digital');
  const [paid, setPaid] = useState<Paid>('one_off');
  const [amount, setAmount] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    const cents = Math.round(Number(amount) * 100);
    if (paid !== 'free' && !(cents > 0)) throw new UserError('Put in what it costs, or choose Free.');
    const made = await api<Product>('/products', 'POST', { name, type });
    await api(`/products/${made.id}/prices`, 'POST', {
      kind: paid, label: '', currency: currency(), amount: paid === 'free' ? 0 : cents,
      ...(paid === 'recurring' ? { interval: 'month' } : {}),
    });
    onDone(await api<Product>(`/products/${made.id}`), paid);
  });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="form-grid">
        <Field label="Name" value={name} onValue={setName} required placeholder="My course" />
        <Select label="What it is" value={type} onValue={(v) => setType(v as ProductType)} options={TYPES} />
        <Select label="How it's paid" value={paid} onValue={(v) => setPaid(v as Paid)} options={PAID} />
        {paid !== 'free' && <Field label={`Price (${currency()})`} type="number" min={0} step="any" value={amount} onValue={setAmount} required placeholder="49.00" />}
      </div>
      <p class="hint">More prices, payment plans and free trials are on the product's Prices tab.</p>
      <div class="actions">
        <Button type="submit" variant="primary" busy={busy}>Next</Button>
        <button type="button" class="link-btn" onClick={onSkip}>I've done this</button>
      </div>
    </form>
  );
}

type Source = 'file' | 'pages' | 'existing';

function WhatItOpens({ product, onDone }: { product: Product; onDone: () => void }) {
  const [source, setSource] = useState<Source>('file');
  const [file, setFile] = useState<File | null>(null);
  const [part, setPart] = useState(0);
  const [title, setTitle] = useState(product.name);
  const [picked, setPicked] = useState('');
  const [made] = useLoad(async () => {
    const lists = await Promise.all([
      api<{ data: FileInfo[] }>('/files'),
      api<{ data: Array<{ id: string; title: string }> }>('/collections'),
      api<{ data: Array<{ id: string; title: string }> }>('/programmes'),
      api<{ data: Array<{ id: string; title: string }> }>('/series'),
    ]);
    const kinds = ['file', 'collection', 'programme', 'series'] as const;
    return kinds.flatMap((kind, n) => lists[n]!.data.map((x) => ({ value: `${kind}:${x.id}`, label: x.title })));
  });
  const existing = made.state === 'ready' ? made.data : [];
  const { busy, error, onSubmit } = useSubmit(async () => {
    let unlock: { kind: string; target_id: string };
    if (source === 'file') {
      if (!file) throw new UserError('Choose a file.');
      const up = await uploadFile(file, { onProgress: setPart });
      unlock = { kind: 'file', target_id: up.id };
    } else if (source === 'pages') {
      const collection = await api<{ id: string }>('/collections', 'POST', { title });
      unlock = { kind: 'collection', target_id: collection.id };
    } else {
      const [kind, id] = picked.split(':');
      if (!kind || !id) throw new UserError('Choose something.');
      unlock = { kind, target_id: id };
    }
    await api(`/products/${product.id}/unlocks`, 'PUT', { unlocks: [unlock] });
    onDone();
  });
  const choices: Array<[Source, string]> = [['file', 'A file to download (a book, a recording)'], ['pages', 'Pages I’ll write'], ...(existing.length ? [['existing', 'Something I’ve already made'] as [Source, string]] : [])];
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <Select label="What do people get?" value={source} onValue={(v) => setSource(v as Source)} options={choices} />
      {source === 'file' && (
        <label class="field">
          <span class="field__label">The file</span>
          <input type="file" onChange={(e) => setFile(e.currentTarget.files?.[0] ?? null)} />
          {busy && part > 0 && <span class="hint">Uploading… {Math.round(part * 100)}%</span>}
        </label>
      )}
      {source === 'pages' && (
        <>
          <Field label="What to call them" value={title} onValue={setTitle} required />
          <p class="hint">You'll write the pages under Content. Courses and live sessions are there too.</p>
        </>
      )}
      {source === 'existing' && (
        <Select label="Which" value={picked} onValue={setPicked} options={[['', 'Choose…'], ...existing.map((x): [string, string] => [x.value, x.label])]} />
      )}
      <div class="actions">
        <Button type="submit" variant="primary" busy={busy}>Next</Button>
        <button type="button" class="link-btn" onClick={onDone}>Later</button>
      </div>
    </form>
  );
}

function GoLive({ product, onDone }: { product: Product; onDone: () => void }) {
  const [live, setLive] = useState(product.status === 'live');
  const [portal] = useLoad(() => api<{ url: string }>('/settings/portal'));
  const { busy, error, onSubmit } = useSubmit(async () => {
    await api(`/products/${product.id}`, 'PATCH', { status: 'live' });
    setLive(true);
  });
  const link = portal.state === 'ready' ? `${portal.data.url}/buy/${product.slug}` : '';
  if (!live) {
    return (
      <form class="form" onSubmit={onSubmit}>
        {error && <Notice tone="error">{error}</Notice>}
        <p>Nobody can buy {product.name} until it's live. You can take it off sale any time.</p>
        <div class="actions">
          <Button type="submit" variant="primary" busy={busy}>Make it live</Button>
          <button type="button" class="link-btn" onClick={onDone}>Not yet</button>
        </div>
      </form>
    );
  }
  return (
    <div class="form">
      <p>It's live. Send this link to people, or put it on your website:</p>
      {link && <CopyText text={link} />}
      <div class="actions">
        {link && <a class="btn" href={link} target="_blank" rel="noopener">See it as a buyer</a>}
        <Button variant="primary" onClick={onDone}>Next</Button>
      </div>
    </div>
  );
}

function Payments({ onDone }: { onDone: () => void }) {
  const [info] = useLoad(() => api<DashboardInfo>('/dashboard'));
  const ready = info.state === 'ready' && info.data.steps.find((s) => s.key === 'stripe')?.done;
  return (
    <div class="form">
      {ready
        ? <p>Payments are set up. The money goes straight to you.</p>
        : <p>So people can pay you, connect Stripe (cards) or PayPal. It takes a few minutes, and you only do it once.</p>}
      <div class="actions">
        {!ready && <Button variant="primary" onClick={() => navigate('/settings?tab=payments')}>Set up payments</Button>}
        <button type="button" class={ready ? 'btn btn--primary' : 'link-btn'} onClick={onDone}>{ready ? 'Finish' : 'Later'}</button>
      </div>
    </div>
  );
}
