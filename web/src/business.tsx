/**
 * Members ·
 * web/src/business.tsx
 *
 * What the business sells (its business types), and the product templates that brings:
 * the picker used in Welcome and Settings, and the template cards used when adding a product.
 *
 * Copyright (c) 2026 Gavin Melhuish
 * MIT License; see LICENSE in the project root.
 * SPDX-License-Identifier: MIT
 */

import { useState } from 'preact/hooks';
import { currency } from './accountSettings';
import { api, type Business, type BusinessType, type Product, type Template } from './api';
import { Button, Field, Notice, useSubmit, UserError } from './ui';

/** Tick what the business sells. Saves with the button; `onSaved` gets the new state. */
export function BusinessTypes({ business, onSaved, action = 'Save' }: { business: Business; onSaved: (b: Business) => void; action?: string }) {
  const [types, setTypes] = useState<BusinessType[]>(business.types);
  const [saved, setSaved] = useState(false);
  const flip = (key: BusinessType) => { setSaved(false); setTypes(types.includes(key) ? types.filter((t) => t !== key) : [...types, key]); };
  const { busy, error, onSubmit } = useSubmit(async () => {
    if (!types.length) throw new UserError('Tick at least one.');
    onSaved(await api<Business>('/settings/business', 'PUT', { types }));
    setSaved(true);
  });
  return (
    <form class="form" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && action === 'Save' && <Notice tone="success">Saved.</Notice>}
      <div class="choice-grid" role="group" aria-label="What you sell">
        {business.choices.map((c) => (
          <label key={c.key} class={`choice${types.includes(c.key) ? ' is-on' : ''}`}>
            <input type="checkbox" checked={types.includes(c.key)} onChange={() => flip(c.key)} />
            <span><strong>{c.name}</strong><small class="muted">{c.about}</small></span>
          </label>
        ))}
      </div>
      <p class="hint">Tick more than one if you sell more than one kind of thing. The first you tick sets the words members see, such as "classes left".</p>
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>{action}</Button></div>
    </form>
  );
}

/** Template cards: the business's own kinds first, the rest folded away. */
export function TemplatePicker({ templates, picked, onPick }: { templates: Template[]; picked: string; onPick: (t: Template) => void }) {
  const ours = templates.filter((t) => t.suggested || t.key === 'other');
  const rest = templates.filter((t) => !t.suggested && t.key !== 'other');
  const [more, setMore] = useState(ours.length <= 1 || rest.some((t) => t.key === picked));
  const card = (t: Template) => (
    <label key={t.key} class={`choice${picked === t.key ? ' is-on' : ''}`}>
      <input type="radio" name="template" checked={picked === t.key} onChange={() => onPick(t)} />
      <span><strong>{t.name}</strong><small class="muted">{t.about}</small></span>
    </label>
  );
  return (
    <div class="templates">
      <div class="choice-grid" role="radiogroup" aria-label="What kind of product">{ours.map(card)}</div>
      {rest.length > 0 && (more
        ? <div class="choice-grid" role="radiogroup" aria-label="Other kinds">{rest.map(card)}</div>
        : <button type="button" class="link-btn" onClick={() => setMore(true)}>Show other kinds of product</button>)}
    </div>
  );
}

/** Make a product from a template, with its first price if the template has one and a price
 * was given. Returns the product as it is afterwards. */
export async function makeFromTemplate(template: Template, name: string, amount: string): Promise<Product> {
  const made = await api<Product>('/products', 'POST', { name, template: template.key });
  const shape = template.price;
  if (shape) {
    const cents = shape.kind === 'free' ? 0 : Math.round(Number(amount) * 100);
    if (shape.kind !== 'free' && !(cents > 0)) return made;
    await api(`/products/${made.id}/prices`, 'POST', { label: '', currency: currency(), amount: cents, ...shape });
  }
  return api<Product>(`/products/${made.id}`);
}

/** How a template's price reads next to its amount field: "Price (AUD) each month". */
export function priceLabel(t: Template): string {
  const p = t.price;
  if (!p || p.kind === 'free') return '';
  const each = p.kind === 'recurring' ? ` each ${p.interval ?? 'month'}` : p.kind === 'plan' ? ` each payment (${p.payments ?? 3})` : '';
  return `Price (${currency()})${each}`;
}

/** The name, and price when the template takes one, for a picked template. */
export function TemplateFields({ template, name, onName, amount, onAmount }: {
  template: Template; name: string; onName: (v: string) => void; amount: string; onAmount: (v: string) => void;
}) {
  const label = priceLabel(template);
  return (
    <div class="form-grid">
      <Field label="Name" value={name} onValue={onName} required placeholder={template.example || 'My product'} />
      {label && <Field label={label} type="number" min={0} step="any" value={amount} onValue={onAmount} placeholder="Add it later on the Prices tab" />}
    </div>
  );
}
