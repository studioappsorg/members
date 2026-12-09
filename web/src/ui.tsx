/** Small building blocks shared by every screen. */

import type { ComponentChildren } from 'preact';
import { useCallback, useEffect, useRef, useState } from 'preact/hooks';
import { useBoxHead } from './recordbox';
import { formatDateTime } from './accountSettings';
import { ApiError } from './api';

// ---------------------------------------------------------------------------
// Data loading

export type Loaded<T> =
  | { state: 'loading' }
  | { state: 'error'; error: string }
  | { state: 'ready'; data: T };

/**
 * Run `load` on mount (and when `reload` is called); track loading and errors.
 * A reload keeps showing what's there until the fresh data arrives, so forms on the
 * page keep their messages and nothing jumps; new `deps` start from "loading".
 */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []): [Loaded<T>, () => void] {
  const [result, setResult] = useState<Loaded<T>>({ state: 'loading' });
  const [version, setVersion] = useState(0);
  const loadedFor = useRef<unknown[] | null>(null);
  useEffect(() => {
    let current = true;
    const previous = loadedFor.current;
    const sameDeps = previous !== null && previous.length === deps.length && deps.every((d, i) => Object.is(d, previous[i]));
    loadedFor.current = deps;
    if (!sameDeps) setResult({ state: 'loading' });
    load()
      .then((data) => current && setResult({ state: 'ready', data }))
      .catch((error: unknown) => current && setResult({ state: 'error', error: describe(error) }));
    return () => {
      current = false;
    };
  }, [...deps, version]);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return [result, reload];
}

/** A problem found before asking the server, worded for the person. */
export class UserError extends Error {}

export function describe(error: unknown): string {
  if (error instanceof ApiError) return error.summary;
  if (error instanceof UserError) return error.message;
  if (error instanceof TypeError) return "Couldn't reach Members. Check your connection and try again.";
  return 'Something went wrong. Please try again.';
}

export function Loading({ result, children }: { result: Loaded<unknown>; children: () => ComponentChildren }) {
  if (result.state === 'loading') return <p class="muted">Loading…</p>;
  if (result.state === 'error') return <Notice tone="error">{result.error}</Notice>;
  return <>{children()}</>;
}

// ---------------------------------------------------------------------------
// Layout

export function PageHeader({ title, intro, actions }: { title: string; intro?: string; actions?: ComponentChildren }) {
  // In a record's box the box shows the title.
  const boxed = useBoxHead();
  useEffect(() => boxed?.({ title, intro }), [boxed, title, intro]);
  if (boxed) return actions ? <div class="page-header__actions box-record__actions">{actions}</div> : null;
  return (
    <header class="page-header">
      <div>
        <h1>{title}</h1>
        {intro && <p class="muted">{intro}</p>}
      </div>
      {actions && <div class="page-header__actions">{actions}</div>}
    </header>
  );
}

/** A tab's parts, one at a time. Each stays as it was left while its tab is open. */
export function Parts({ label, parts }: { label: string; parts: Array<[name: string, body: () => ComponentChildren]> }) {
  const [at, setAt] = useState(0);
  const opened = useRef(new Set([0]));
  opened.current.add(at);
  return (
    <>
      <div class="segmented parts" role="group" aria-label={label}>
        {parts.map(([name], i) => <button key={name} type="button" class={i === at ? 'is-active' : ''} aria-pressed={i === at} onClick={() => setAt(i)}>{name}</button>)}
      </div>
      {parts.map(([name, body], i) => opened.current.has(i) && <div key={name} hidden={i !== at}>{body()}</div>)}
    </>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ComponentChildren }) {
  return (
    <div class="empty">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'error' | 'success'; children: ComponentChildren }) {
  return (
    <div class={`notice notice--${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      {children}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Forms

let fields = 0;
/** Not made from the label: a box can have a field with the same label as one on the page behind
 * it. (Nor useId: the boxes ask() shows are drawn separately, where it counts from the start again.) */
function useFieldId(id?: string): string {
  const [made] = useState(() => `field-${++fields}`);
  return id ?? made;
}

interface FieldProps {
  label: string;
  value: string;
  onValue: (value: string) => void;
  hint?: string;
  id?: string;
  type?: 'text' | 'email' | 'password' | 'url' | 'number';
  required?: boolean;
  autoComplete?: string;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: 'any';
}

export function Field({ label, hint, value, onValue, id, type = 'text', ...input }: FieldProps) {
  const fieldId = useFieldId(id);
  return (
    <label class="field" for={fieldId}>
      <span>{label}</span>
      {/* Preact's typings split <input> props by `type`, so one shared element needs the cast. */}
      <input
        id={fieldId}
        type={type as 'text'}
        value={value}
        onInput={(e) => onValue(e.currentTarget.value)}
        {...input}
      />
      {hint && <small class="muted">{hint}</small>}
    </label>
  );
}

interface ButtonProps {
  children: ComponentChildren;
  variant?: 'primary' | 'plain' | 'danger';
  busy?: boolean;
  type?: 'button' | 'submit';
  disabled?: boolean;
  onClick?: () => void;
}

export function Button({ variant = 'plain', busy, children, disabled, type = 'button', onClick }: ButtonProps) {
  return (
    <button type={type} class={`btn btn--${variant}`} disabled={disabled || busy} aria-busy={busy} onClick={onClick}>
      {busy ? 'Working…' : children}
    </button>
  );
}

export function TextArea({ label, hint, value, onValue, id, rows = 3, required, placeholder }: {
  label: string; value: string; onValue: (value: string) => void;
  hint?: string; id?: string; rows?: number; required?: boolean; placeholder?: string;
}) {
  const fieldId = useFieldId(id);
  return (
    <label class="field" for={fieldId}>
      <span>{label}</span>
      <textarea id={fieldId} rows={rows} value={value} required={required} placeholder={placeholder}
                onInput={(e) => onValue(e.currentTarget.value)} />
      {hint && <small class="muted">{hint}</small>}
    </label>
  );
}

export function Select({ label, hint, value, onValue, id, options }: {
  label: string; value: string; onValue: (value: string) => void;
  options: Array<[value: string, label: string]>; hint?: string; id?: string;
}) {
  const fieldId = useFieldId(id);
  return (
    <label class="field" for={fieldId}>
      <span>{label}</span>
      <select id={fieldId} value={value} onChange={(e) => onValue(e.currentTarget.value)}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      {hint && <small class="muted">{hint}</small>}
    </label>
  );
}

export function Checkbox({ label, checked, onChecked, hint, disabled }: {
  label: ComponentChildren; checked: boolean; onChecked: (checked: boolean) => void; hint?: string; disabled?: boolean;
}) {
  return (
    <label class="check">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChecked(e.currentTarget.checked)} />
      <span>
        {label}
        {hint && <small class="muted">{hint}</small>}
      </span>
    </label>
  );
}

/** A value that only updates once `delay` ms pass without changes (for search boxes). */
export function useDebounced<T>(value: T, delay = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

/** Form submission with a busy flag and an error message. */
export function useSubmit(action: () => Promise<void>): {
  busy: boolean;
  error: string | null;
  onSubmit: (event: Event) => void;
} {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const onSubmit = (event: Event) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    action()
      .catch((e: unknown) => setError(describe(e)))
      .finally(() => setBusy(false));
  };
  return { busy, error, onSubmit };
}

// ---------------------------------------------------------------------------
// Formatting

export function formatDate(iso: string | null): string {
  return iso ? formatDateTime(new Date(iso)) : '—';
}

export function count(n: number, singular: string, plural = `${singular}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? singular : plural}`;
}

/** Beside something StudioHub looks after for every app. */
export function FromHub({ href }: { href: string }) {
  return <a href={href} target="_top">Change in StudioHub</a>;
}

/** Text with a Copy button, for values people paste somewhere else. */
export function CopyText({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span class="copy">
      <code>{text}</code>
      <button type="button" class="copy__button" onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
      }}>{copied ? 'Copied' : 'Copy'}</button>
    </span>
  );
}
