/** Boxes over the page: a form to fill in, or a question before something that matters. */

import { Modal, Steps } from '@studioapps/ui';
import { render, type ComponentChildren, type RefObject } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { Button, Field, Notice, Select } from './ui';

/** Start typing straight away (not on a phone, where the keyboard would cover the box). */
function useFirstField(form: RefObject<HTMLFormElement>, again: unknown = 0): void {
  useEffect(() => {
    if (innerWidth <= 760) return;
    // Once the box has opened, which would move the focus itself.
    const soon = setTimeout(() => form.current?.querySelector<HTMLElement>('.ui-modal__body :is(input, select, textarea):not(:disabled)')?.focus());
    return () => clearTimeout(soon);
  }, [again]);
}

/** A form in a box. `extra` goes beside Cancel, away from the main button. */
export function FormBox({ title, intro, action, busy, disabled, error, extra, close = 'Cancel', onSubmit, onClose, children }: {
  title: string;
  intro?: ComponentChildren;
  /** The main button's words. */
  action: string;
  busy?: boolean;
  disabled?: boolean;
  error?: string | null;
  extra?: ComponentChildren;
  /** Words for going back. */
  close?: string;
  onSubmit: (event: Event) => void;
  onClose: () => void;
  children: ComponentChildren;
}) {
  const form = useRef<HTMLFormElement>(null);
  useFirstField(form as RefObject<HTMLFormElement>);
  return (
    <Modal title={title} intro={intro} onClose={onClose}>
      <form class="ui-modal__form" ref={form} onSubmit={onSubmit}>
        <div class="ui-modal__body">
          <div class="form">
            {error && <Notice tone="error">{error}</Notice>}
            {children}
          </div>
        </div>
        <div class="ui-modal__foot">
          <Button type="submit" variant="primary" busy={busy} disabled={disabled}>{action}</Button>
          <span class="row-actions">
            {extra}
            <Button onClick={onClose}>{close}</Button>
          </span>
        </div>
      </form>
    </Modal>
  );
}

/** A longer form, a step at a time. Something new goes Next, Next; changing something can open any step. */
export function StepBox({ title, intro, steps, action, isNew, dirty, busy, error, onSubmit, onClose }: {
  title: string;
  intro?: ComponentChildren;
  steps: Array<[name: string, body: () => ComponentChildren]>;
  action: string;
  isNew: boolean;
  /** Something has been typed: ask before closing. */
  dirty: boolean;
  busy: boolean;
  error: string | null;
  onSubmit: (event: Event) => void;
  onClose: () => void;
}) {
  const last = steps.length - 1;
  const [at, setAt] = useState(0);
  const [reached, setReached] = useState(isNew ? 0 : last);
  const form = useRef<HTMLFormElement>(null);
  useFirstField(form as RefObject<HTMLFormElement>, at);
  const next = isNew && at < last;
  const go = (n: number) => { setAt(n); setReached((r) => Math.max(r, n)); };
  // What's on a step is checked before leaving it, so something missing is asked for where it goes.
  const onStep = (n: number) => { if (n < at || form.current?.reportValidity()) go(n); };
  const close = async () => {
    if (!dirty || (await ask('Close without saving?', 'Close it', 'What you typed will be lost.'))) onClose();
  };
  return (
    <Modal title={title} intro={intro} onClose={() => void close()}>
      <form class="ui-modal__form" ref={form} onSubmit={(e) => {
        if (!next) return onSubmit(e);
        e.preventDefault();
        go(at + 1);
      }}>
        <Steps label={title} steps={steps.map(([name]) => name)} at={at} reached={reached} onStep={onStep} />
        <div class="ui-modal__body">
          <div class="form">
            {error && <Notice tone="error">{error}</Notice>}
            {steps[at]![1]()}
          </div>
        </div>
        <div class="ui-modal__foot">
          <span class="row-actions">
            <Button key={next ? 'next' : 'save'} type="submit" variant="primary" busy={busy}>{next ? 'Next' : action}</Button>
            {next && <Button busy={busy} onClick={() => { if (form.current?.reportValidity()) onSubmit(new Event('submit')); }}>{action} now</Button>}
          </span>
          <span class="row-actions">
            {at > 0 && <Button onClick={() => go(at - 1)}>Back</Button>}
            <Button onClick={() => void close()}>Cancel</Button>
          </span>
        </div>
      </form>
    </Modal>
  );
}

/** Show a box from anywhere, until it's answered. */
function show<T>(box: (answer: (value: T) => void) => ComponentChildren): Promise<T> {
  return new Promise((resolve) => {
    const place = document.createElement('div');
    document.body.append(place);
    render(<>{box((value) => {
      render(null, place);
      place.remove();
      resolve(value);
    })}</>, place);
  });
}

/** Ask before something that matters: `if (await ask('Delete it?', 'Delete')) …`. */
export function ask(question: string, yes: string, detail?: string): Promise<boolean> {
  return show<boolean>((answer) => (
    <Modal title={question} onClose={() => answer(false)}>
      {detail && <div class="ui-modal__body"><p>{detail}</p></div>}
      <div class="ui-modal__foot">
        <Button variant="danger" onClick={() => answer(true)}>{yes}</Button>
        <Button onClick={() => answer(false)}>No, go back</Button>
      </div>
    </Modal>
  ));
}

interface Question {
  title: string;
  intro?: string;
  label: string;
  /** The main button's words. */
  yes: string;
  value?: string;
  type?: 'text' | 'number' | 'url';
  /** It can be left empty. */
  optional?: boolean;
  min?: number;
  max?: number;
  /** Choose one of these, in place of typing. */
  options?: Array<[value: string, label: string]>;
}

/** Ask for one thing, such as a name or which stage. Null if they go back. */
export function askFor(question: Question): Promise<string | null> {
  return show<string | null>((answer) => <One question={question} onAnswer={answer} />);
}

function One({ question: q, onAnswer }: { question: Question; onAnswer: (value: string | null) => void }) {
  const [value, setValue] = useState(q.value ?? q.options?.[0]?.[0] ?? '');
  return (
    <FormBox title={q.title} intro={q.intro} action={q.yes} onClose={() => onAnswer(null)}
             onSubmit={(e) => { e.preventDefault(); if (q.options || q.optional || value.trim()) onAnswer(value.trim()); }}>
      {q.options
        ? <Select label={q.label} value={value} onValue={setValue} options={q.options} />
        : <Field label={q.label} type={q.type} min={q.min} max={q.max} value={value} onValue={setValue} required={!q.optional} />}
    </FormBox>
  );
}
