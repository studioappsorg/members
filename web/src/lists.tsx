import type { FileInfo } from './api';

/** Up, down: a list's order. */
export function Order({ n, of, name, move }: { n: number; of: number; name: string; move: (by: number) => void }) {
  return (
    <>
      <button type="button" class="icon-btn" aria-label={`Move ${name} up`} disabled={n === 0} onClick={() => move(-1)}>↑</button>
      <button type="button" class="icon-btn" aria-label={`Move ${name} down`} disabled={n === of - 1} onClick={() => move(1)}>↓</button>
    </>
  );
}

export function moved<T>(list: T[], n: number, by: number): T[] {
  const next = [...list];
  const [x] = next.splice(n, 1);
  next.splice(n + by, 0, x!);
  return next;
}

export function FilePicker({ files, chosen, onChosen }: { files: FileInfo[]; chosen: string[]; onChosen: (ids: string[]) => void }) {
  const left = files.filter((f) => !chosen.includes(f.id));
  return (
    <div class="field"><span>Files</span>
      {chosen.map((id) => { const f = files.find((x) => x.id === id); return f && <span key={id} class="tag tag--big">{f.title}<button type="button" aria-label={`Remove ${f.title}`} onClick={() => onChosen(chosen.filter((x) => x !== id))}>×</button></span>; })}
      <select value="" onChange={(e) => { if (e.currentTarget.value) onChosen([...chosen, e.currentTarget.value]); }}><option value="">Attach a file…</option>{left.map((f) => <option key={f.id} value={f.id}>{f.title}</option>)}</select>
    </div>
  );
}
