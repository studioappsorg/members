/** What members read and take: courses, pages, live sessions and announcements. */

import { Pages } from '@studioapps/ui';
import { useRef, useState } from 'preact/hooks';
import { api, type Collection, type FileInfo, type PageItem } from '../api';
import { ask, askFor, FormBox } from '../box';
import { useDirty, useTitle } from '../hooks';
import { Announcements, Questions } from './Announcements';
import { Courses } from './Courses';
import { SeriesList } from './Sessions';
import { MarkdownField, settled } from '../markdown';
import { FilePicker, moved, Order } from '../lists';
import { Link, navigate, rowLink } from '../router';
import { Tabs, type Tab } from '../tabs';
import { Button, Checkbox, count, CopyText, describe, EmptyState, Field, Loading, Notice, PageHeader, useLoad, useSubmit } from '../ui';

const TABS: Tab[] = [
  ['courses', 'Courses', () => <Courses />], ['pages', 'Pages', () => <Collections />], ['sessions', 'Live sessions', () => <SeriesList />],
  ['news', 'Announcements', () => <Announcements />], ['questions', 'Questions', () => <Questions />],
];

export function ContentPage() {
  useTitle('Content');
  return (
    <>
      <PageHeader title="Content" intro="What members learn, read and join. Add it to a product to share it." />
      <Tabs label="Content" tabs={TABS} />
    </>
  );
}

export function Collections() {
  const [result] = useLoad(() => api<{ data: Collection[] }>('/collections'));
  const [error, setError] = useState<string | null>(null);
  const add = async () => {
    const title = await askFor({ title: 'Add a collection', intro: 'A collection is a set of pages, in order.', label: 'What it’s called', yes: 'Add' });
    if (title) api<Collection>('/collections', 'POST', { title }).then((c) => navigate(`/content/collections/${c.id}`)).catch((e) => setError(describe(e)));
  };
  return (
    <>
      <div class="toolbar"><Button variant="primary" onClick={() => void add()}>Add a collection</Button></div>
      {error && <Notice tone="error">{error}</Notice>}
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No collections yet"><p>A collection is a set of pages, in order.</p></EmptyState> : (
        <Pages items={result.data.data} row={42}>{(shown) => <table class="table"><thead><tr><th>Collection</th><th>Pages</th></tr></thead><tbody>{shown.map((c) => (
          <tr key={c.id} {...rowLink(`/content/collections/${c.id}`)}><td><Link href={`/content/collections/${c.id}`} class="row-link"><strong>{c.title}</strong></Link></td><td>{count(c.items.length, 'page')}</td></tr>
        ))}</tbody></table>}</Pages>
      ))}</Loading>
    </>
  );
}

export function CollectionPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<Collection>(`/collections/${id}`), [id]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  useTitle(result.state === 'ready' ? result.data.title : null);
  const act = (work: Promise<unknown>, then = reload) => { setError(null); work.then(then).catch((e) => setError(describe(e))); };
  return (
    <Loading result={result}>{() => {
      if (result.state !== 'ready') return null;
      const c = result.data;
      const add = () => act(api<PageItem>(`/collections/${id}/items`, 'POST', { title: 'New page' }).then((p) => navigate(`/content/pages/${p.id}`)), () => undefined);
      const remove = async () => { if (await ask(`Delete ${c.title}?`, 'Delete it', 'All its pages go too.')) act(api(`/collections/${id}`, 'DELETE'), () => navigate('/content?tab=pages')); };
      return (
        <>
          <p class="crumbs"><Link href="/content?tab=pages">← Pages</Link></p>
          <PageHeader title={c.title} intro={c.summary} actions={<>
            <Button variant="danger" onClick={() => void remove()}>Delete</Button>
            <Button onClick={() => setEditing(true)}>Rename</Button>
            <Button variant="primary" onClick={add}>Add a page</Button>
          </>} />
          {error && <Notice tone="error">{error}</Notice>}
          {c.items.length === 0 ? <EmptyState title="No pages yet"><p>Press Add a page to write the first.</p></EmptyState> : (
            <section class="card"><Pages items={c.items} row={47} head={30}>{(shown) => <ul class="plain-list">{shown.map((i) => {
              const n = c.items.indexOf(i);
              return (
                <li key={i.id}><span><Link href={`/content/pages/${i.id}`}>{i.title}</Link>{i.status === 'draft' && <span class="badge badge--grey">Draft</span>}{i.preview && <span class="badge badge--blue">Free preview</span>}</span>
                  <span class="row-actions"><Order n={n} of={c.items.length} name={i.title} move={(by) => act(api(`/collections/${id}/order`, 'PUT', { ids: moved(c.items, n, by).map((x) => x.id) }))} /></span></li>
              );
            })}</ul>}</Pages></section>
          )}
          {editing && <EditCollection c={c} onClose={() => setEditing(false)} onDone={() => { setEditing(false); reload(); }} />}
        </>
      );
    }}</Loading>
  );
}

function EditCollection({ c, onDone, onClose }: { c: Collection; onDone: () => void; onClose: () => void }) {
  const [title, setTitle] = useState(c.title);
  const [summary, setSummary] = useState(c.summary);
  const { busy, error, onSubmit } = useSubmit(async () => { await api(`/collections/${c.id}`, 'PUT', { title, summary }); onDone(); });
  return (
    <FormBox title="Rename" action="Save" busy={busy} error={error} onSubmit={onSubmit} onClose={onClose}>
      <Field label="What it’s called" value={title} onValue={setTitle} required />
      <Field label="One line about it" value={summary} onValue={setSummary} />
    </FormBox>
  );
}

export function ItemPage({ id }: { id: string }) {
  const [result] = useLoad(async () => {
    const [item, files, portal] = await Promise.all([api<PageItem>(`/items/${id}`), api<{ data: FileInfo[] }>('/files'), api<{ url: string }>('/settings/portal')]);
    return { item, files: files.data, portal: portal.url };
  }, [id]);
  return <Loading result={result}>{() => result.state === 'ready' && <ItemForm {...result.data} />}</Loading>;
}

function ItemForm({ item, files, portal }: { item: PageItem; files: FileInfo[]; portal: string }) {
  const [v, setV] = useState({ title: item.title, body: item.body, video_url: item.video_url, preview: item.preview, status: item.status, file_ids: item.file_ids });
  const [dirty, setDirty] = useState(false);
  const latest = useRef(v);
  latest.current = v;
  useTitle(v.title);
  useDirty(dirty);
  const set = (patch: Partial<typeof v>) => { setV((x) => ({ ...x, ...patch })); setDirty(true); };
  const { busy, error, onSubmit } = useSubmit(async () => { await settled(); await api(`/items/${item.id}`, 'PUT', latest.current); setDirty(false); });
  const back = `/content/collections/${item.collection_id}`;
  const [problem, setProblem] = useState<string | null>(null);
  const remove = async () => {
    if (!(await ask(`Delete ${v.title}?`, 'Delete it'))) return;
    setDirty(false);
    api(`/items/${item.id}`, 'DELETE').then(() => navigate(back)).catch((e) => setProblem(describe(e)));
  };
  return (
    <>
      <p class="crumbs"><Link href={back}>← Back to the collection</Link></p>
      <form class="tabform" onSubmit={onSubmit}>
        {(error ?? problem) && <Notice tone="error">{error ?? problem}</Notice>}
        <div class="tabform__top">
          <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
          <span class="save-status" role="status">{dirty ? 'Not saved yet' : 'Saved'}</span>
          <Button type="submit" variant="primary" busy={busy}>Save</Button>
        </div>
        <Tabs label="Page" tabs={[
          ['words', 'Words', () => <MarkdownField label="Page" value={v.body} onValue={(body) => set({ body })} />],
          ['extras', 'Video and files', () => <div class="card form-card">
            <Field label="Video link (optional)" value={v.video_url} onValue={(video_url) => set({ video_url })} placeholder="https://vimeo.com/…" hint="Vimeo, YouTube or Bunny Stream." />
            <FilePicker files={files} chosen={v.file_ids} onChosen={(file_ids) => set({ file_ids })} />
          </div>],
          ['publish', 'Publishing', () => <div class="card form-card">
            <Checkbox label="Published" checked={v.status === 'published'} onChecked={(on) => set({ status: on ? 'published' : 'draft' })} hint="Members can't see drafts." />
            <Checkbox label="Free preview" checked={v.preview} onChecked={(preview) => set({ preview })} hint="Anyone can read it without signing in. Its files stay private." />
            {v.preview && v.status === 'published' && <p class="small">Share it: <CopyText text={`${portal}/preview/${item.id}`} /></p>}
            <div><Button variant="danger" onClick={() => void remove()}>Delete this page</Button></div>
          </div>],
        ]} />
      </form>
    </>
  );
}
