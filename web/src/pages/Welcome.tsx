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
import { api, type Business, type DashboardInfo, type FileInfo, type Product, type Template } from '../api';
import { BusinessTypes, makeFromTemplate, TemplateFields, TemplatePicker } from '../business';
import { Link, navigate } from '../router';
import { useIsOwner } from '../session';
import { uploadFile } from '../upload';
import { Button, CopyText, Field, Loading, Notice, PageHeader, Select, UserError, useLoad, useSubmit } from '../ui';

type Paid = 'free' | 'one_off' | 'recurring';

export function Welcome() {
  const owner = useIsOwner();
  const [loaded] = useLoad(() => api<Business>('/settings/business'));
  const [saved, setSaved] = useState<Business | null>(null);
  const [step, setStep] = useState<number | null>(null);
  const [product, setProduct] = useState<Product | null>(null);
  const [paid, setPaid] = useState<Paid>('one_off');
  if (loaded.state !== 'ready') return <Loading result={loaded}>{() => null}</Loading>;
  const business = saved ?? loaded.data;
  // Owners start by saying what they sell, unless they have.
  const first = owner && !loaded.data.chosen ? 0 : 1;
  const at = step ?? first;
  const last = owner ? 4 : 3;
  return (
    <>
      <PageHeader title="Let's get you selling" intro="A few quick steps. You can change everything later, and skip anything you've done." />
      <ol class="steps">
        {owner && (
          <Step n={0} label="1" at={at} title="What you sell" done={at > 0}>
            <BusinessTypes business={business} action="Next" onSaved={(b) => { setSaved(b); setStep(1); }} />
          </Step>
        )}
        <Step n={1} label={owner ? '2' : '1'} at={at} title="Your first product" done={at > 1}>
          <FirstProduct business={business} onDone={(p, how) => { setProduct(p); setPaid(how); setStep(2); }} onSkip={() => setStep(last + 1)} />
        </Step>
        <Step n={2} label={owner ? '3' : '2'} at={at} title="What people get" done={at > 2}>
          {product && <WhatItOpens product={product} onDone={() => setStep(3)} />}
        </Step>
        <Step n={3} label={owner ? '4' : '3'} at={at} title="Make it live, and share its link" done={at > 3}>
          {product && <GoLive product={product} onDone={() => setStep(owner && paid !== 'free' ? 4 : last + 1)} />}
        </Step>
        {owner && (
          <Step n={4} label="5" at={at} title="Take payments" done={at > 4}>
            <Payments onDone={() => setStep(5)} />
          </Step>
        )}
      </ol>
      {at > last && (
        <div class="welcome__done">
          <Notice tone="success">You're set. Products, content and members are all at the top.</Notice>
          <div class="actions"><Link href="/dashboard" class="btn btn--primary">Go to the dashboard</Link></div>
        </div>
      )}
    </>
  );
}

function Step({ n, label, at, title, done, children }: { n: number; label: string; at: number; title: string; done: boolean; children: ComponentChildren }) {
  const open = n === at;
  return (
    <li class={`step${open ? ' is-open' : ''}${done ? ' is-done' : ''}`}>
      <div class="step__head"><span class="step__mark">{done ? '✓' : label}</span><strong>{title}</strong></div>
      {open && <div class="step__body">{children}</div>}
    </li>
  );
}

function FirstProduct({ business, onDone, onSkip }: { business: Business; onDone: (p: Product, paid: Paid) => void; onSkip: () => void }) {
  const [template, setTemplate] = useState<Template>(business.templates[0]!);
  const [name, setName] = useState('');
  const [amount, setAmount] = useState('');
  const { busy, error, onSubmit } = useSubmit(async () => {
    const kind = template.price?.kind;
    if (kind && kind !== 'free' && !(Number(amount) > 0)) throw new UserError('Put in what it costs.');
    const made = await makeFromTemplate(template, name, amount);
    onDone(made, kind === 'free' ? 'free' : kind === 'recurring' || kind === 'plan' ? 'recurring' : 'one_off');
  });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <TemplatePicker templates={business.templates} picked={template.key} onPick={setTemplate} />
      <TemplateFields template={template} name={name} onName={setName} amount={amount} onAmount={setAmount} />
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
