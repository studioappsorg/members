import { useState } from 'preact/hooks';
import { api, apiUrl, type FileInfo } from '../api';
import { useTitle } from '../hooks';
import { Button, describe, EmptyState, formatDate, Loading, Notice, PageHeader, useLoad } from '../ui';
import { size, uploadFile } from '../upload';

export function FilesPage() {
  useTitle('Files');
  const [result, reload] = useLoad(() => api<{ data: FileInfo[] }>('/files'));
  const [progress, setProgress] = useState<{ name: string; part: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const send = async (files: FileList | null, file_id?: string) => {
    setError(null);
    try {
      for (const file of Array.from(files ?? [])) {
        setProgress({ name: file.name, part: 0 });
        await uploadFile(file, { file_id, onProgress: (part) => setProgress({ name: file.name, part }) });
      }
      reload();
    } catch (e) {
      setError(describe(e));
    } finally {
      setProgress(null);
    }
  };
  const act = (work: Promise<unknown>) => { work.then(reload).catch((e) => setError(describe(e))); };
  const rename = (f: FileInfo) => { const title = prompt('What members see it called:', f.title); if (title) act(api(`/files/${f.id}`, 'PATCH', { title })); };
  return (
    <>
      <PageHeader title="Files" intro="What members download. Add a file to a product, page or lesson to share it." />
      {error && <Notice tone="error">{error}</Notice>}
      <label class="dropzone card" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void send(e.dataTransfer?.files ?? null); }}>
        {progress ? <span role="status">Sending {progress.name}: {Math.round(progress.part * 100)}%</span> : <><strong>Drop files here, or choose them</strong>
          <input type="file" multiple onChange={(e) => { void send(e.currentTarget.files); e.currentTarget.value = ''; }} /></>}
      </label>
      <div style={{ height: '16px' }} />
      <Loading result={result}>{() => result.state === 'ready' && (result.data.data.length === 0 ? <EmptyState title="No files yet" /> : (
        <table class="table">
          <thead><tr><th>File</th><th>Size</th><th>Downloads</th><th /></tr></thead>
          <tbody>{result.data.data.map((f) => (
            <tr key={f.id}>
              <td><strong>{f.title}</strong><div class="muted small">{f.filename !== f.title && `${f.filename} · `}{formatDate(f.updated_at)}{f.versions > 1 && ` · version ${f.versions}`}</div></td>
              <td class="small">{size(f.size)}</td><td class="small">{f.downloads.toLocaleString()}</td>
              <td class="table__actions"><span class="row-actions">
                <a class="btn" href={apiUrl(`/files/${f.id}/download`)}>Download</a>
                <label class="btn">New version<input type="file" class="sr-only" onChange={(e) => void send(e.currentTarget.files, f.id)} /></label>
                <Button onClick={() => rename(f)}>Rename</Button>
                <Button variant="danger" onClick={() => confirm(`Delete ${f.title}? Members can't download it any more.`) && act(api(`/files/${f.id}`, 'DELETE'))}>Delete</Button>
              </span></td>
            </tr>
          ))}</tbody>
        </table>
      ))}</Loading>
    </>
  );
}
