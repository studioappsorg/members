/** Bring members in from a CSV. */

import { useState } from 'preact/hooks';
import { apiUrl, uploadForm, type ImportResult } from '../api';
import { useTitle } from '../hooks';
import { Link } from '../router';
import { Button, Checkbox, count, describe, Notice, PageHeader } from '../ui';

export function ImportMembers() {
  useTitle('Import members');
  const [file, setFile] = useState<File | null>(null);
  const [welcome, setWelcome] = useState(false);
  const [seen, setSeen] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (path: string, f: File): Promise<ImportResult | null> => {
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append('file', f);
      form.append('welcome', String(welcome));
      return await uploadForm<ImportResult>(path, form);
    } catch (e) {
      setError(describe(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  const choose = async (f: File | null) => { setFile(f); setDone(null); setSeen(f ? await send('/members/import/preview', f) : null); };
  return (
    <>
      <p class="crumbs"><Link href="/members">← Members</Link></p>
      <PageHeader title="Import members" intro="From a CSV file, such as an export from Kajabi or Teachable." />
      {error && <Notice tone="error">{error}</Notice>}
      {done ? <Notice tone="success">Added {count(done.added ?? 0, 'member')} and gave access {count(done.given ?? 0, 'time')}. <Link href="/members">See your members</Link></Notice> : (
        <section class="card form-card">
          <p class="small">The first row names the columns: <code>email</code> is needed, and <code>name</code>, <code>product</code> and <code>ends_on</code> (a date like 2027-06-30) are optional. Products must already be here, with the same name. <a href={apiUrl('/members/import-template')}>Download an example</a></p>
          <label class="field"><span>CSV file</span><input type="file" accept=".csv,text/csv" onChange={(e) => void choose(e.currentTarget.files?.[0] ?? null)} /></label>
          {seen && <>
            <p><strong>{count(seen.members, 'member')}</strong>, {count(Object.keys(seen.products).length, 'product')}{seen.problem_count > 0 && <>, <strong>{count(seen.problem_count, 'row')} with problems</strong></>}.</p>
            {Object.entries(seen.products).length > 0 && <ul class="problems">{Object.entries(seen.products).map(([name, n]) => <li key={name}>{name}: {n}</li>)}</ul>}
            {seen.problem_count > 0 && <Notice tone="error">These rows will be left out:<ul class="problems">{seen.problems.map((p) => <li key={`${p.line}${p.problem}`}>Line {p.line}: {p.problem}</li>)}</ul></Notice>}
            <Checkbox label="Email each new member a link to their library" checked={welcome} onChecked={setWelcome} hint="Leave this off to check everything first." />
            <div><Button variant="primary" busy={busy} disabled={seen.members === 0} onClick={() => { if (file) void send('/members/import', file).then(setDone); }}>Import</Button></div>
          </>}
        </section>
      )}
    </>
  );
}
