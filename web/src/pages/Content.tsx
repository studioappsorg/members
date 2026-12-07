/** What members read and take: courses, pages, live sessions and announcements. */

import type { JSX } from 'preact';
import { useRef, useState } from 'preact/hooks';
import { api, type Collection, type FileInfo, type PageItem } from '../api';
import { useDirty, useTitle } from '../hooks';
import { Announcements, Questions } from './Announcements';
import { Courses } from './Courses';
import { SeriesList } from './Sessions';
import { MarkdownField, settled } from '../markdown';
import { FilePicker, moved, Order } from '../lists';
import { Link, navigate, useQuery } from '../router';
import { Button, Checkbox, count, CopyText, describe, EmptyState, Field, Loading, Notice, PageHeader, useLoad, useSubmit } from '../ui';

const TABS: Array<[key: string, label: string, render: () => JSX.Element]> = [
  ['courses', 'Courses', () => <Courses />], ['pages', 'Pages', () => <Collections />], ['sessions', 'Live sessions', () => <SeriesList />],
  ['news', 'Announcements', () => <Announcements />], ['questions', 'Questions', () => <Questions />],
];

export function ContentPage() {
  useTitle('Content');
  const tab = useQuery().get('tab') ?? 'courses';
  return (
    <>
      <PageHeader title="Content" intro="What members learn, read and join. Add it to a product to share it." />
      <div class="tabs" role="tablist">{TABS.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} class={tab === key ? 'is-active' : ''} onClick={() => navigate(`/content?tab=${key}`)}>{label}</button>)}</div>
      {(TABS.find(([key]) => key === tab) ?? TABS[0]!)[2]()}
    </>
  );
}

export function Collections() {
  const [result] = useLoad(() => api<{ data: Collection[] }>('/collections'));
  const add = async () => { const title = prompt('What is the collection called?'); if (title) navigate(`/content/collections/${(await api<Collection>('/collections', 'POST', { title })).id}`); };
  return (
    <>
      <div class="toolbar"><Button variant="primary" onClick={() => void add()}>Add a collection</Button></div>
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No collections yet"><p>A collection is a set of pages, in order.</p></EmptyState> : (
        <table class="table"><thead><tr><th>Collection</th><th>Pages</th></tr></thead><tbody>{result.data.data.map((c) => (
          <tr key={c.id}><td><Link href={`/content/collections/${c.id}`} class="row-link"><strong>{c.title}</strong></Link></td><td>{count(c.items.length, 'page')}</td></tr>
        ))}</tbody></table>
      ))}</Loading>
    </>
  );
}

export function CollectionPage({ id }: { id: string }) {
  const [result, reload] = useLoad(() => api<Collection>(`/collections/${id}`), [id]);
  const [error, setError] = useState<string | null>(null);
  useTitle(result.state === 'ready' ? result.data.title : null);
  const act = (work: Promise<unknown>, then = reload) => { setError(null); work.then(then).catch((e) => setError(describe(e))); };
  return (
    <Loading result={result}>{() => {
      if (result.state !== 'ready') return null;
      const c = result.data;
      const add = () => act(api<PageItem>(`/collections/${id}/items`, 'POST', { title: 'New page' }).then((p) => navigate(`/content/pages/${p.id}`)), () => undefined);
      return (
        <>
          <p class="crumbs"><Link href="/content?tab=pages">← Pages</Link></p>
          <PageHeader title={c.title} intro={c.summary} actions={<>
            <Button onClick={() => { const title = prompt('What is it called?', c.title); if (title) act(api(`/collections/${id}`, 'PUT', { title, summary: c.summary })); }}>Rename</Button>
            <Button onClick={() => { const summary = prompt('One line about it:', c.summary); if (summary !== null) act(api(`/collections/${id}`, 'PUT', { title: c.title, summary })); }}>Describe</Button>
            <Button variant="primary" onClick={add}>Add a page</Button>
          </>} />
          {error && <Notice tone="error">{error}</Notice>}
          <section class="card"><ul class="plain-list">{c.items.map((i, n) => (
            <li key={i.id}><span><Link href={`/content/pages/${i.id}`}>{i.title}</Link>{i.status === 'draft' && <span class="badge badge--grey">Draft</span>}{i.preview && <span class="badge badge--blue">Free preview</span>}</span>
              <span class="row-actions"><Order n={n} of={c.items.length} name={i.title} move={(by) => act(api(`/collections/${id}/order`, 'PUT', { ids: moved(c.items, n, by).map((x) => x.id) }))} /></span></li>
          ))}</ul>{c.items.length === 0 && <p class="muted">No pages yet.</p>}</section>
          <div class="danger-zone"><Button variant="danger" onClick={() => confirm(`Delete ${c.title} and all its pages?`) && act(api(`/collections/${id}`, 'DELETE'), () => navigate('/content?tab=pages'))}>Delete this collection</Button></div>
        </>
      );
    }}</Loading>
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
  return (
    <>
      <p class="crumbs"><Link href={back}>← Back to the collection</Link></p>
      <form class="card form-card" onSubmit={onSubmit}>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Title" value={v.title} onValue={(title) => set({ title })} required />
        <Field label="Video link (optional)" value={v.video_url} onValue={(video_url) => set({ video_url })} placeholder="https://vimeo.com/…" hint="Vimeo, YouTube or Bunny Stream." />
        <MarkdownField label="Page" value={v.body} onValue={(body) => set({ body })} />
        <FilePicker files={files} chosen={v.file_ids} onChosen={(file_ids) => set({ file_ids })} />
        <Checkbox label="Published" checked={v.status === 'published'} onChecked={(on) => set({ status: on ? 'published' : 'draft' })} hint="Members can't see drafts." />
        <Checkbox label="Free preview" checked={v.preview} onChecked={(preview) => set({ preview })} hint="Anyone can read it without signing in. Its files stay private." />
        {v.preview && v.status === 'published' && <p class="small">Share it: <CopyText text={`${portal}/preview/${item.id}`} /></p>}
        <div class="actions"><Button type="submit" variant="primary" busy={busy}>Save</Button><span class="save-status" role="status">{dirty ? 'Not saved yet' : 'Saved'}</span>
          <Button variant="danger" onClick={() => { if (confirm(`Delete ${v.title}?`)) void api(`/items/${item.id}`, 'DELETE').then(() => navigate(back)); }}>Delete</Button></div>
      </form>
    </>
  );
}
