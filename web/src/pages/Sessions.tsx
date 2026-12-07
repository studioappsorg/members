/** Live sessions: series, their dates, recordings and who came. */

import { useState } from 'preact/hooks';
import { api, type Occurrence, type Series } from '../api';
import { useTitle } from '../hooks';
import { Link, navigate } from '../router';
import { Tabs } from '../tabs';
import { Button, Checkbox, count, describe, EmptyState, Field, formatDate, Loading, Notice, PageHeader, Select, TextArea, useLoad, useSubmit } from '../ui';

const REPEATS: Array<[Series['repeats'], string]> = [['none', 'Just once'], ['weekly', 'Every week'], ['fortnightly', 'Every fortnight'], ['monthly', 'Every month']];

export function SeriesList() {
  const [result] = useLoad(() => api<{ data: Series[] }>('/series'));
  const [adding, setAdding] = useState(false);
  const blank: Form = { title: '', description: '', starts: '', minutes: 60, repeats: 'none', until: null, join_url: '', remind_day: true, remind_hour: true };
  return (
    <>
      {adding ? <SeriesForm initial={blank} onCancel={() => setAdding(false)} onSave={async (v) => navigate(`/content/sessions/${(await api<Series>('/series', 'POST', v)).id}`)} />
        : <div class="toolbar"><Button variant="primary" onClick={() => setAdding(true)}>Add a live session</Button></div>}
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? !adding && <EmptyState title="No live sessions yet"><p>Group meetings at set times, on Zoom, Google Meet or anything with a link.</p></EmptyState> : (
        <table class="table"><thead><tr><th>Session</th><th>Next</th></tr></thead><tbody>{result.data.data.map((s) => {
          const next = s.occurrences.find((o) => !o.cancelled && new Date(o.ends_at) > new Date());
          return <tr key={s.id}><td><Link href={`/content/sessions/${s.id}`} class="row-link"><strong>{s.title}</strong></Link> <span class="muted small">{REPEATS.find(([k]) => k === s.repeats)![1]}</span></td><td class="small">{next ? formatDate(next.starts_at) : 'None'}</td></tr>;
        })}</tbody></table>
      ))}</Loading>
    </>
  );
}

type Form = Omit<Series, 'id' | 'timezone' | 'occurrences'>;

function SeriesForm({ initial, onSave, onCancel }: { initial: Form; onSave: (v: Form) => Promise<void>; onCancel?: () => void }) {
  const [v, setV] = useState(initial);
  const set = (patch: Partial<Form>) => setV({ ...v, ...patch });
  const { busy, error, onSubmit } = useSubmit(() => onSave({ ...v, until: v.until || null }));
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
      <TextArea label="What it's about" value={v.description} onValue={(description) => set({ description })} />
      <div class="form-grid">
        <label class="field"><span>Starts</span><input type="datetime-local" required value={v.starts} onInput={(e) => set({ starts: e.currentTarget.value.slice(0, 16) })} /><small class="muted">In your business's time zone. Members see their own.</small></label>
        <Field label="Minutes" type="number" value={String(v.minutes)} onValue={(n) => set({ minutes: Number(n) || 60 })} />
        <Select label="Happens" value={v.repeats} onValue={(r) => set({ repeats: r as Series['repeats'] })} options={REPEATS} />
        {v.repeats !== 'none' && <label class="field"><span>Until</span><input type="date" required value={v.until ?? ''} onInput={(e) => set({ until: e.currentTarget.value })} /></label>}
      </div>
      <Field label="Meeting link" type="url" value={v.join_url} onValue={(join_url) => set({ join_url })} placeholder="https://zoom.us/j/…" hint="Members can use it from 15 minutes before the start." />
      <div class="form-grid"><Checkbox label="Email a reminder the day before" checked={v.remind_day} onChecked={(remind_day) => set({ remind_day })} />
      <Checkbox label="Email a reminder an hour before" checked={v.remind_hour} onChecked={(remind_hour) => set({ remind_hour })} /></div>
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Save</Button>{onCancel && <Button onClick={onCancel}>Cancel</Button>}</div>
    </form>
  );
}

export function SeriesPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<Series>(`/series/${id}`), [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <Body s={result.data} reload={reload} />}</Loading>;
}

function Body({ s, reload }: { s: Series; reload: () => void }) {
  useTitle(s.title);
  const [error, setError] = useState<string | null>(null);
  const act = (work: Promise<unknown>) => { setError(null); work.then(reload).catch((e) => setError(describe(e))); };
  const { id, timezone, occurrences, ...form } = s;
  const { title, description, starts, minutes, repeats, until, join_url, remind_day, remind_hour } = form;
  const now = new Date();
  return (
    <>
      <p class="crumbs"><Link href="/content?tab=sessions">← Live sessions</Link></p>
      <PageHeader title={s.title} intro={`Times are for ${timezone.replace(/_/g, ' ')}.`} actions={<Button variant="danger" onClick={() => { if (confirm(`Delete ${s.title} and all its sessions?`)) void api(`/series/${id}`, 'DELETE').then(() => navigate('/content?tab=sessions')); }}>Delete</Button>} />
      {error && <Notice tone="error">{error}</Notice>}
      <Tabs label={s.title} tabs={[
        ['dates', 'Dates', () => <section class="card"><h2 class="card__title">{count(occurrences.length, 'session')}</h2><ul class="plain-list">{occurrences.map((o) => <Row key={o.id} o={o} past={new Date(o.ends_at) < now} act={act} />)}</ul></section>],
        ['settings', 'Settings', () => <SeriesForm key={id} initial={{ title, description, starts, minutes, repeats, until, join_url, remind_day, remind_hour }} onSave={async (v) => { await api(`/series/${id}`, 'PUT', v); reload(); }} />],
      ]} />
    </>
  );
}

function Row({ o, past, act }: { o: Occurrence; past: boolean; act: (work: Promise<unknown>) => void }) {
  const [open, setOpen] = useState(false);
  const change = (body: Record<string, unknown>) => act(api(`/occurrences/${o.id}`, 'PATCH', body));
  return (
    <li style={{ flexWrap: 'wrap' }}>
      <span>{formatDate(o.starts_at)}{o.cancelled && <span class="badge badge--red">Cancelled</span>}{o.moved && <span class="badge badge--amber">Moved</span>}{o.recording_url && <span class="badge badge--green">Recorded</span>}</span>
      <Button onClick={() => setOpen(!open)}>{open ? 'Close' : 'Change'}</Button>
      {open && <div class="inset" style={{ flexBasis: '100%' }}>
        {past ? <><Recording o={o} change={change} /><Came id={o.id} /></> : <span class="row-actions">
          {!o.cancelled && <Button onClick={() => { const starts = prompt('New time (like 2026-12-09T19:00):', o.slot); if (starts) change({ starts }); }}>Move</Button>}
          {o.cancelled ? <Button onClick={() => change({ cancelled: false })}>Put it back on</Button>
            : <Button variant="danger" onClick={() => confirm('Cancel it, and email the members?') && change({ cancelled: true })}>Cancel it</Button>}
        </span>}
      </div>}
    </li>
  );
}

function Recording({ o, change }: { o: Occurrence; change: (body: Record<string, unknown>) => void }) {
  const [url, setUrl] = useState(o.recording_url);
  return <div class="inline-form"><Field id={`rec-${o.id}`} label="Recording on Vimeo" value={url} onValue={setUrl} placeholder="https://vimeo.com/…" /><Button variant="primary" onClick={() => change({ recording_url: url })}>Save</Button></div>;
}

function Came({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<{ data: Array<{ id: string; name: string; came: boolean }> }>(`/occurrences/${id}/attendance`), [id]);
  if (result.state !== 'ready' || !result.data.data.length) return null;
  const people = result.data.data;
  const tick = (who: string, came: boolean) => { void api(`/occurrences/${id}/attendance`, 'PUT', { member_ids: people.filter((p) => (p.id === who ? came : p.came)).map((p) => p.id) }).then(reload); };
  return <details><summary>Who came ({people.filter((p) => p.came).length})</summary>{people.map((p) => <Checkbox key={p.id} label={p.name} checked={p.came} onChecked={(c) => tick(p.id, c)} />)}</details>;
}
