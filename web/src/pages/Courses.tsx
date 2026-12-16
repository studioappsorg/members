/** Courses: modules, lessons and their steps. */

import { Pages } from '@studioapps/ui';
import { useRef, useState } from 'preact/hooks';
import { api, type FileInfo, type LessonInfo, type Programme, type Series, type Step, type StepKind } from '../api';
import { ask, askFor } from '../box';
import { useDirty, useTitle } from '../hooks';
import { moved, Order } from '../lists';
import { MarkdownField, settled } from '../markdown';
import { Link, navigate, rowLink } from '../router';
import { Tabs } from '../tabs';
import { Button, Checkbox, CopyText, count, describe, EmptyState, Field, Loading, Notice, PageHeader, Select, TextArea, useLoad, useSubmit } from '../ui';

export function Courses() {
  const [result] = useLoad(() => api<{ data: Programme[] }>('/programmes'));
  const [error, setError] = useState<string | null>(null);
  const add = async () => {
    const title = await askFor({ title: 'Add a course', label: 'What it’s called', yes: 'Add' });
    if (title) api<Programme>('/programmes', 'POST', { title }).then((c) => navigate(`/content/courses/${c.id}`)).catch((e) => setError(describe(e)));
  };
  return (
    <>
      <div class="toolbar"><Button variant="primary" onClick={() => void add()}>Add a course</Button></div>
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No courses yet"><p>A course has modules, and modules have lessons.</p></EmptyState> : (
        <Pages items={result.data.data} row={42}>{(shown) => <table class="table"><thead><tr><th>Course</th><th>Lessons</th></tr></thead><tbody>{shown.map((c) => (
          <tr key={c.id} {...rowLink(`/content/courses/${c.id}`)}><td><Link href={`/content/courses/${c.id}`} class="row-link"><strong>{c.title}</strong></Link>{!c.published && <span class="badge badge--grey">Draft</span>}</td><td>{c.modules.reduce((n, m) => n + m.lessons.length, 0)}</td></tr>
        ))}</tbody></table>}</Pages>
      ))}</Loading>
    </>
  );
}

type Act = (work: Promise<unknown>) => void;

export function CoursePage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<Programme>(`/programmes/${id}`), [id]);
  const [error, setError] = useState<string | null>(null);
  const act: Act = (work) => { setError(null); work.then(reload).catch((e) => setError(describe(e))); };
  return <Loading result={result}>{() => result.state === 'ready' && <Body c={result.data} error={error} act={act} reload={reload} />}</Loading>;
}

function Body({ c, error, act, reload }: { c: Programme; error: string | null; act: Act; reload: () => void }) {
  useTitle(c.title);
  const addModule = async () => { const title = await askFor({ title: 'Add a module', label: 'What it’s called', yes: 'Add' }); if (title) act(api(`/programmes/${c.id}/modules`, 'POST', { title })); };
  const remove = async () => { if (await ask(`Delete ${c.title}?`, 'Delete it', 'Everyone’s progress in it goes too.')) act(api(`/programmes/${c.id}`, 'DELETE').then(() => navigate('/content?tab=courses'))); };
  return (
    <>
      <p class="crumbs"><Link href="/content?tab=courses">← Courses</Link></p>
      <PageHeader title={c.title} actions={<Button variant="primary" onClick={() => void addModule()}>Add a module</Button>} />
      {error && <Notice tone="error">{error}</Notice>}
      <Tabs label={c.title} tabs={[
        ['lessons', 'Lessons', () => <>
          {c.modules.length === 0 && <EmptyState title="No modules yet"><p>Add a module, then lessons in it.</p></EmptyState>}
          {c.modules.map((m, n) => <Module key={m.id} c={c} m={m} n={n} act={act} />)}
        </>],
        ['about', 'About', () => <Settings key={c.id} c={c} onSaved={reload} />],
        ['progress', 'Progress', () => <Progress id={c.id} />],
        ['delete', 'Delete', () => <section class="card form-card"><p class="muted">Deleting a course also deletes everyone's progress in it.</p><div><Button variant="danger" onClick={() => void remove()}>Delete this course</Button></div></section>],
      ]} />
    </>
  );
}

function Module({ c, m, n, act }: { c: Programme; m: Programme['modules'][number]; n: number; act: Act }) {
  const add = async () => { const title = await askFor({ title: 'Add a lesson', label: 'What it’s called', yes: 'Add' }); if (title) act(api<LessonInfo>(`/modules/${m.id}/lessons`, 'POST', { title }).then((l) => navigate(`/content/lessons/${l.id}`))); };
  const remove = async () => { if (await ask(`Delete ${m.title}?`, 'Delete it', m.lessons.length ? 'Its lessons go too.' : undefined)) act(api(`/modules/${m.id}`, 'DELETE')); };
  const rename = async () => { const title = await askFor({ title: 'Rename', label: 'What it’s called', yes: 'Rename', value: m.title }); if (title) act(api(`/modules/${m.id}`, 'PUT', { title })); };
  return (
    <section class="card">
      <div class="card__titlebar"><h2 class="card__title">{m.title}</h2><span class="row-actions">
        <Order n={n} of={c.modules.length} name={m.title} move={(by) => act(api(`/programmes/${c.id}/order`, 'PUT', { ids: moved(c.modules, n, by).map((x) => x.id) }))} />
        <Button onClick={() => void rename()}>Rename</Button>
        <Button variant="danger" onClick={() => void remove()}>Delete</Button>
      </span></div>
      <ul class="plain-list">{m.lessons.map((l, i) => (
        <li key={l.id}><span><Link href={`/content/lessons/${l.id}`}>{l.title}</Link>{l.steps === 0 && <span class="badge badge--amber">Empty</span>}{!l.required && <span class="badge badge--grey">Optional</span>}{l.preview && <span class="badge badge--blue">Free preview</span>}</span>
          <span class="row-actions"><Order n={i} of={m.lessons.length} name={l.title} move={(by) => act(api(`/modules/${m.id}/order`, 'PUT', { ids: moved(m.lessons, i, by).map((x) => x.id) }))} /></span></li>
      ))}</ul>
      <div><Button onClick={() => void add()}>Add a lesson</Button></div>
    </section>
  );
}

function Settings({ c, onSaved }: { c: Programme; onSaved: () => void }) {
  const { id, modules, ...rest } = c;
  const [v, setV] = useState({ title: rest.title, summary: rest.summary, pacing: rest.pacing, drip_days: rest.drip_days, group_url: rest.group_url, published: rest.published, certificate: rest.certificate, cert_line: rest.cert_line });
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<typeof v>) => { setV({ ...v, ...patch }); setSaved(false); };
  const { busy, error, onSubmit } = useSubmit(async () => { await api(`/programmes/${id}`, 'PUT', v); setSaved(true); onSaved(); });
  const [groups] = useLoad(() => api<{ data: GroupChoice[]; hub: boolean }>('/programmes/groups'));
  const choices = groups.state === 'ready' ? groups.data.data : [];
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      <h2>About the course</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {saved && <Notice tone="success">Saved.</Notice>}
      <div class="form-grid"><Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
        {choices.length > 0 ? (
          <Select label="Its group" value={v.group_url} onValue={(group_url) => set({ group_url })}
                  options={[['', 'No group'], ...choices.map((g): [string, string] => [g.url, `${g.name}${g.access === 'paid' ? '' : ` (${g.access})`}`]),
                            ...(v.group_url && !choices.some((g) => g.url === v.group_url) ? [[v.group_url, v.group_url] as [string, string]] : [])]}
                  hint="From Groups. Members are told about it on the buy page, in their email, on their home page and in every lesson." />
        ) : (
          <Field label="Group link (optional)" type="url" value={v.group_url} onValue={(group_url) => set({ group_url })} hint="Where members of this course talk to each other, e.g. a group in Groups. Members are told about it on the buy page, in their email, on their home page and in every lesson." />
        )}</div>
      <TextArea label="What it's about" value={v.summary} onValue={(summary) => set({ summary })} />
      <Select label="Lessons open" value={v.pacing} onValue={(p) => set({ pacing: p as Programme['pacing'] })} options={[['open', 'All at once'], ['drip', 'A module at a time, on a schedule'], ['sequential', 'Each when the one before is done']]} />
      {v.pacing === 'drip' && <Field label="Days between modules" type="number" value={String(v.drip_days)} onValue={(n) => set({ drip_days: Number(n) || 1 })} />}
      <div class="form-grid"><Checkbox label="Published" checked={v.published} onChecked={(published) => set({ published })} hint={`Members can't see drafts. ${modules.length === 0 ? 'Add lessons first.' : ''}`} />
      <Checkbox label="Give a certificate" checked={v.certificate} onChecked={(certificate) => set({ certificate })} hint="When every lesson that isn't optional is done." /></div>
      {v.certificate && <Field label="Extra line on the certificate" value={v.cert_line} onValue={(cert_line) => set({ cert_line })} placeholder="12 hours of study" />}
      <div><Button type="submit" variant="primary" busy={busy}>Save</Button></div>
    </form>
  );
}

interface GroupChoice { id: string; name: string; url: string; access: string }

interface Standing { id: string; name: string; done: number; of: number; complete: boolean; at: string }

function Progress({ id }: { id: string }) {
  const [result] = useLoad(() => api<{ data: Standing[] }>(`/programmes/${id}/progress`), [id]);
  if (result.state !== 'ready') return <Loading result={result}>{() => null}</Loading>;
  if (result.data.data.length === 0) return <EmptyState title="No one yet"><p>Members who can open this course show here.</p></EmptyState>;
  return (
    <section class="card"><h2 class="card__title">{count(result.data.data.length, 'member')}</h2><Pages items={result.data.data} row={38} head={30}>{(shown) => <ul class="plain-list">{shown.map((s) => (
      <li key={s.id}><Link href={`/members/${s.id}`}>{s.name}</Link><span class="muted small">{s.complete ? 'Finished' : `${s.done} of ${s.of} · ${s.at}`}</span></li>
    ))}</ul>}</Pages></section>
  );
}

const KINDS: Array<[StepKind, string]> = [['read', 'Something to read'], ['video', 'A video'], ['pdf', 'A file'], ['session', 'A live session']];

export function LessonPage({ id }: { id: string }) {
  const [result, reload] = useLoad(async () => {
    const [lesson, files, series, portal] = await Promise.all([api<LessonInfo>(`/lessons/${id}`), api<{ data: FileInfo[] }>('/files'), api<{ data: Series[] }>('/series'), api<{ url: string }>('/settings/portal')]);
    return { lesson, files: files.data, series: series.data, portal: portal.url };
  }, [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <LessonBody {...result.data} reload={reload} />}</Loading>;
}

function LessonBody({ lesson, files, series, portal, reload }: { lesson: LessonInfo; files: FileInfo[]; series: Series[]; portal: string; reload: () => void }) {
  const [v, setV] = useState({ title: lesson.title, required: lesson.required, preview: lesson.preview, group_post_url: lesson.group_post_url ?? '' });
  const [thread, setThread] = useState(lesson.group_post_url ?? '');
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useTitle(lesson.title);
  const act: Act = (work) => { setError(null); work.then(() => { setEditing(null); reload(); }).catch((e) => setError(describe(e))); };
  const save = (patch: Partial<typeof v>) => { const next = { ...v, ...patch }; setV(next); act(api(`/lessons/${lesson.id}`, 'PUT', next)); };
  const back = `/content/courses/${lesson.programme_id}`;
  const blank: Step = { id: '', kind: 'read', title: '', body: '', url: '', file_id: null, series_id: null };
  const rename = async () => { const title = await askFor({ title: 'Rename', label: 'What it’s called', yes: 'Rename', value: v.title }); if (title) save({ title }); };
  const remove = async () => { if (await ask(`Delete ${lesson.title}?`, 'Delete it')) { setError(null); api(`/lessons/${lesson.id}`, 'DELETE').then(() => navigate(back)).catch((e) => setError(describe(e))); } };
  const removeStep = async (s: Step) => { if (await ask('Delete this step?', 'Delete it')) act(api(`/steps/${s.id}`, 'DELETE')); };
  const saved = () => { setEditing(null); reload(); };
  // One at a time: while a step's being written, the others are out of the way.
  const writing = editing === 'new' ? blank : lesson.steps.find((s) => s.id === editing);
  const steps = () => writing ? (
    <StepForm key={editing} step={writing} files={files} series={series} onCancel={() => setEditing(null)}
              onSave={(body) => (writing.id ? api(`/steps/${writing.id}`, 'PUT', body) : api(`/lessons/${lesson.id}/steps`, 'POST', body)).then(saved)} />
  ) : (
    <>
      <div class="toolbar"><Button variant="primary" onClick={() => setEditing('new')}>Add a step</Button></div>
      {lesson.steps.length === 0 ? <EmptyState title="No steps yet"><p>Members see this lesson once it has one.</p></EmptyState> : (
        <section class="card"><Pages items={lesson.steps} row={58} head={30}>{(shown) => <ul class="plain-list">{shown.map((s) => {
          const n = lesson.steps.indexOf(s);
          return (
            <li key={s.id}><span class="step-words"><strong>{n + 1}. {s.title || KINDS.find(([k]) => k === s.kind)![1]}</strong> <span class="muted small one-line">{s.kind === 'read' ? s.body.slice(0, 120) : s.url || files.find((f) => f.id === s.file_id)?.title || series.find((x) => x.id === s.series_id)?.title}</span></span>
              <span class="row-actions"><Order n={n} of={lesson.steps.length} name={`step ${n + 1}`} move={(by) => act(api(`/lessons/${lesson.id}/order`, 'PUT', { ids: moved(lesson.steps, n, by).map((x) => x.id) }))} />
                <Button onClick={() => setEditing(s.id)}>Edit</Button><Button variant="danger" onClick={() => void removeStep(s)}>Delete</Button></span></li>
          );
        })}</ul>}</Pages></section>
      )}
    </>
  );
  return (
    <>
      <p class="crumbs"><Link href={back}>← Back to the course</Link></p>
      <PageHeader title={lesson.title} actions={<>
        <Button variant="danger" onClick={() => void remove()}>Delete</Button>
        <Button onClick={() => void rename()}>Rename</Button></>} />
      {error && <Notice tone="error">{error}</Notice>}
      <Tabs label={lesson.title} tabs={[
        ['steps', 'Steps', steps],
        ['settings', 'Settings', () => <section class="card form-card">
          <Checkbox label="Needed to finish the course" checked={v.required} onChecked={(required) => save({ required })} />
          <Checkbox label="Free preview" checked={v.preview} onChecked={(preview) => save({ preview })} hint="Anyone can see its videos and words without signing in." />
          {v.preview && <p class="small">Share it: <CopyText text={`${portal}/try/${lesson.id}`} /></p>}
          <Field label="Its thread in the course's group (optional)" type="url" value={thread} onValue={setThread}
                 hint="A post's address in Groups. Discuss in the group opens it; empty opens the group." />
          {thread !== v.group_post_url && <div><Button variant="primary" onClick={() => save({ group_post_url: thread.trim() })}>Save the thread</Button></div>}
        </section>],
      ]} />
    </>
  );
}

function StepForm({ step, files, series, onSave, onCancel }: { step: Step; files: FileInfo[]; series: Series[]; onSave: (body: Omit<Step, 'id'>) => Promise<unknown>; onCancel: () => void }) {
  const [v, setV] = useState<Omit<Step, 'id'>>({ kind: step.kind, title: step.title, body: step.body, url: step.url, file_id: step.file_id, series_id: step.series_id });
  const latest = useRef(v);
  latest.current = v;
  useDirty(true);
  const set = (patch: Partial<typeof v>) => setV((x) => ({ ...x, ...patch }));
  const { busy, error, onSubmit } = useSubmit(async () => {
    await settled();
    const x = latest.current;
    await onSave({ ...x, url: x.kind === 'video' ? x.url : '', file_id: x.kind === 'pdf' ? x.file_id : null, series_id: x.kind === 'session' ? x.series_id : null });
  });
  return (
    <form class="card form-card" onSubmit={onSubmit}>
      {error && <Notice tone="error">{error}</Notice>}
      <div class="form-grid">
        <Select label="What it is" value={v.kind} onValue={(k) => set({ kind: k as StepKind })} options={KINDS} />
        <Field label="Heading (optional)" value={v.title} onValue={(title) => set({ title })} />
        {v.kind === 'video' && <Field label="Video link" value={v.url} onValue={(url) => set({ url })} required placeholder="https://vimeo.com/…" hint="Vimeo, YouTube or Bunny Stream." />}
        {v.kind === 'pdf' && <Select label="File" value={v.file_id ?? ''} onValue={(f) => set({ file_id: f || null })} options={[['', 'Choose a file'], ...files.map((f): [string, string] => [f.id, f.title])]} hint="Add files under Files first." />}
        {v.kind === 'session' && <Select label="Live session" value={v.series_id ?? ''} onValue={(s) => set({ series_id: s || null })} options={[['', 'Choose one'], ...series.map((s): [string, string] => [s.id, s.title])]} />}
      </div>
      <MarkdownField label={v.kind === 'read' ? 'Words' : 'Words to go with it (optional)'} value={v.body} onValue={(body) => set({ body })} />
      <div class="actions"><Button type="submit" variant="primary" busy={busy}>Save</Button><Button onClick={onCancel}>Cancel</Button></div>
    </form>
  );
}
