/** Live sessions: series, their dates, recordings and who came. */

import { Pages } from '@studioapps/ui';
import { useState } from 'preact/hooks';
import { api, type Occurrence, type Series } from '../api';
import { ask, FormBox } from '../box';
import { useTitle } from '../hooks';
import { Link, navigate, rowLink } from '../router';
import { Tabs } from '../tabs';
import { Button, Checkbox, describe, EmptyState, Field, formatDate, Loading, Notice, PageHeader, Select, TextArea, useLoad, useSubmit } from '../ui';

const REPEATS: Array<[Series['repeats'], string]> = [['none', 'Just once'], ['weekly', 'Every week'], ['fortnightly', 'Every fortnight'], ['monthly', 'Every month']];

export function SeriesList() {
  const [result] = useLoad(() => api<{ data: Series[] }>('/series'));
  const [adding, setAdding] = useState(false);
  return (
    <>
      <div class="toolbar"><Button variant="primary" onClick={() => setAdding(true)}>Add a live session</Button></div>
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No live sessions yet"><p>Group meetings at set times, on Zoom, Google Meet or anything with a link.</p></EmptyState> : (
        <Pages items={result.data.data} row={42}>{(shown) => <table class="table"><thead><tr><th>Session</th><th>Next</th></tr></thead><tbody>{shown.map((s) => {
          const next = s.occurrences.find((o) => !o.cancelled && new Date(o.ends_at) > new Date());
          return <tr key={s.id} {...rowLink(`/content/sessions/${s.id}`)}><td><Link href={`/content/sessions/${s.id}`} class="row-link"><strong>{s.title}</strong></Link> <span class="muted small">{REPEATS.find(([k]) => k === s.repeats)![1]}</span></td><td class="small">{next ? formatDate(next.starts_at) : 'None'}</td></tr>;
        })}</tbody></table>}</Pages>
      ))}</Loading>
      {adding && <NewSeries onClose={() => setAdding(false)} />}
    </>
  );
}

type Form = Omit<Series, 'id' | 'timezone' | 'occurrences'>;
type Set = (patch: Partial<Form>) => void;

function When({ v, set }: { v: Form; set: Set }) {
  return (
    <div class="form-grid">
      <label class="field"><span>Starts</span><input type="datetime-local" required value={v.starts} onInput={(e) => set({ starts: e.currentTarget.value.slice(0, 16) })} /><small class="muted">In your business's time zone. Members see their own.</small></label>
      <Field label="Minutes" type="number" min={1} value={String(v.minutes)} onValue={(n) => set({ minutes: Number(n) || 60 })} />
      <Select label="Happens" value={v.repeats} onValue={(r) => set({ repeats: r as Series['repeats'] })} options={REPEATS} />
      {v.repeats !== 'none' && <label class="field"><span>Until</span><input type="date" required value={v.until ?? ''} onInput={(e) => set({ until: e.currentTarget.value })} /></label>}
    </div>
  );
}

function Where({ v, set }: { v: Form; set: Set }) {
  return (
    <>
      <Field label="Meeting link" type="url" value={v.join_url} onValue={(join_url) => set({ join_url })} placeholder="https://zoom.us/j/…" hint="Members can use it from 15 minutes before the start." />
      <div class="form-grid"><Checkbox label="Email a reminder the day before" checked={v.remind_day} onChecked={(remind_day) => set({ remind_day })} />
        <Checkbox label="Email a reminder an hour before" checked={v.remind_hour} onChecked={(remind_hour) => set({ remind_hour })} /></div>
    </>
  );
}

function What({ v, set }: { v: Form; set: Set }) {
  return (
    <>
      <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
      <TextArea label="What it's about" value={v.description} onValue={(description) => set({ description })} />
    </>
  );
}

function NewSeries({ onClose }: { onClose: () => void }) {
  const [v, setV] = useState<Form>({ title: '', description: '', starts: '', minutes: 60, repeats: 'none', until: null, join_url: '', remind_day: true, remind_hour: true });
  const set: Set = (patch) => setV({ ...v, ...patch });
  const { busy, error, onSubmit } = useSubmit(async () => {
    navigate(`/content/sessions/${(await api<Series>('/series', 'POST', { ...v, until: v.until || null })).id}`);
  });
  return (
    <FormBox title="Add a live session" action="Add" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
      <When v={v} set={set} />
      <Field label="Meeting link" type="url" value={v.join_url} onValue={(join_url) => set({ join_url })} placeholder="https://zoom.us/j/…" hint="You can add this later, under Settings." />
    </FormBox>
  );
}

function Settings({ s, onSaved }: { s: Series; onSaved: () => void }) {
  const { title, description, starts, minutes, repeats, until, join_url, remind_day, remind_hour } = s;
  const [v, setV] = useState<Form>({ title, description, starts, minutes, repeats, until, join_url, remind_day, remind_hour });
  const [saved, setSaved] = useState(false);
  const set: Set = (patch) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api(`/series/${s.id}`, 'PUT', { ...v, until: v.until || null }); setSaved(true); onSaved(); });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <What v={v} set={set} /><When v={v} set={set} /><Where v={v} set={set} />
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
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
  const [open, setOpen] = useState<Occurrence | null>(null);
  const now = new Date();
  const past = (o: Occurrence) => new Date(o.ends_at) < now;
  const remove = async () => {
    if (!(await ask(`Delete ${s.title}?`, 'Delete it', 'All its sessions go too.'))) return;
    api(`/series/${s.id}`, 'DELETE').then(() => navigate('/content?tab=sessions')).catch((e) => setError(describe(e)));
  };
  const list = (dates: Occurrence[], none: string) => dates.length === 0 ? <p class="muted">{none}</p> : (
    <section class="card"><Pages items={dates} row={47} head={30}>{(shown) => <ul class="plain-list">{shown.map((o) => (
      <li key={o.id}>
        <span>{formatDate(o.starts_at)}{o.cancelled && <span class="badge badge--red">Cancelled</span>}{o.moved && <span class="badge badge--amber">Moved</span>}{o.recording_url && <span class="badge badge--green">Recorded</span>}</span>
        <span class="row-actions"><Button onClick={() => setOpen(o)}>{past(o) ? 'Recording and who came' : 'Change'}</Button></span>
      </li>
    ))}</ul>}</Pages></section>
  );
  const coming = s.occurrences.filter((o) => !past(o));
  const gone = s.occurrences.filter(past).reverse();
  const done = () => { setOpen(null); reload(); };
  return (
    <>
      <p class="crumbs"><Link href="/content?tab=sessions">← Live sessions</Link></p>
      <PageHeader title={s.title} intro={`Set in ${s.timezone.replace(/_/g, ' ')} time.`} actions={<Button variant="danger" onClick={() => void remove()}>Delete</Button>} />
      {error && <Notice tone="error">{error}</Notice>}
      <Tabs label={s.title} tabs={[
        ['dates', `Coming up (${coming.length})`, () => list(coming, 'None coming up. Add more dates under Settings.')],
        ['past', `Past (${gone.length})`, () => list(gone, 'None yet.')],
        ['settings', 'Settings', () => <Settings key={s.id} s={s} onSaved={reload} />],
      ]} />
      {open && (past(open) ? <After o={open} onClose={() => setOpen(null)} onDone={done} /> : <Before o={open} onClose={() => setOpen(null)} onDone={done} />)}
    </>
  );
}

/** One that's coming up: move it, or call it off. */
function Before({ o, onDone, onClose }: { o: Occurrence; onDone: () => void; onClose: () => void }) {
  const [starts, setStarts] = useState(o.slot.slice(0, 16));
  const change = async (body: Record<string, unknown>) => { await api(`/occurrences/${o.id}`, 'PATCH', body); onDone(); };
  const move = useSubmit(() => change({ starts }));
  const off = useSubmit(async () => {
    if (o.cancelled) await change({ cancelled: false });
    else if (await ask('Cancel this session?', 'Cancel it', 'Members are emailed.')) await change({ cancelled: true });
  });
  return (
    <FormBox title={formatDate(o.starts_at)} intro={o.cancelled ? 'This one is cancelled.' : 'Move this one to another time.'} action="Move it" close="Close" busy={move.busy} disabled={o.cancelled} error={move.error ?? off.error}
             onSubmit={move.onSubmit} onClose={onClose}
             extra={<Button variant={o.cancelled ? 'plain' : 'danger'} busy={off.busy} onClick={() => off.onSubmit(new Event('submit'))}>{o.cancelled ? 'Put it back on' : 'Cancel this session'}</Button>}>
      {!o.cancelled && <label class="field"><span>New time</span><input type="datetime-local" required value={starts} onInput={(e) => setStarts(e.currentTarget.value.slice(0, 16))} /><small class="muted">In your business's time zone.</small></label>}
    </FormBox>
  );
}

interface Person { id: string; name: string; came: boolean }

/** One that's been: its recording, and who came. */
function After({ o, onDone, onClose }: { o: Occurrence; onDone: () => void; onClose: () => void }) {
  const [url, setUrl] = useState(o.recording_url);
  const [people, setPeople] = useState<Person[] | null>(null);
  const [result] = useLoad(() => api<{ data: Person[] }>(`/occurrences/${o.id}/attendance`), [o.id]);
  const shown = people ?? (result.state === 'ready' ? result.data.data : []);
  const { busy, error, onSubmit } = useSubmit(async () => {
    if (url !== o.recording_url) await api(`/occurrences/${o.id}`, 'PATCH', { recording_url: url });
    if (people) await api(`/occurrences/${o.id}/attendance`, 'PUT', { member_ids: people.filter((p) => p.came).map((p) => p.id) });
    onDone();
  });
  return (
    <FormBox title={formatDate(o.starts_at)} action="Save" busy={busy} error={error ?? (result.state === 'error' ? result.error : null)} onSubmit={onSubmit} onClose={onClose}>
      <Field label="Recording on Vimeo" value={url} onValue={setUrl} placeholder="https://vimeo.com/…" />
      {shown.length > 0 && <div class="field"><span>Who came ({shown.filter((p) => p.came).length})</span>{shown.map((p) => (
        <Checkbox key={p.id} label={p.name} checked={p.came} onChecked={(came) => setPeople(shown.map((x) => (x.id === p.id ? { ...x, came } : x)))} />
      ))}</div>}
    </FormBox>
  );
}
