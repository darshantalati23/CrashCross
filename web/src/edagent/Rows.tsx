/** The Rows tab: page through the table, or search every row of one column. */
import { FormEvent, useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { api, ApiError, ColumnInfo, Resolution, SessionPayload } from './api';
import { fmt, formatResultValue } from './ResultView';
import { DataTable, ErrorNote, Spinner } from '../components/ui';
import type { Cell, Row } from '../lib/data';

type Mode = 'smart' | 'contains' | 'starts_with';
const MODES: [Mode, string][] = [['smart', 'Matches'], ['contains', 'Contains'], ['starts_with', 'Starts with']];
const EXACT_ONLY: ColumnInfo['kind'][] = ['identifier', 'numeric', 'datetime', 'boolean'];
const PAGE = 50;

/** `match: 'eq'` is literal equality: "Matches" with exact text only, or a chosen label. */
interface Query { column: string; value: string; match: Mode | 'eq'; strict: boolean }

/** What the search did with the typed value, in a sentence, and whether to offer the candidate labels. */
export function explain(search: Query, found: Resolution, column?: ColumnInfo): { text: string; offer?: boolean } | null {
  const typed = `“${search.value.trim()}”`;
  const name = column?.name ?? search.column;
  const literal = ['contains', 'starts_with', 'eq'].includes(found.method);
  const partial = found.method === 'contains' || found.method === 'starts_with';
  const verb = found.method === 'contains' ? 'contains' : found.method === 'starts_with' ? 'starts with' : 'equals';
  // A name is a label, not a person: several rows under one label may be different records. Partial
  // searches return many labels, so this is only said when one label was matched.
  const shared = !partial && column?.role === 'entity' && found.matched_rows > 1
    ? ` ${found.matched_rows.toLocaleString()} rows carry that label; they may be different records.` : '';
  if (found.method.startsWith('text_') && found.matched_rows) {
    return { text: `Showing rows whose text includes ${found.method === 'text_words' ? 'every word of ' : ''}${typed}.` };
  }
  if (found.status === 'matched') {
    if (literal || found.method === 'exact') return shared ? { text: shared.trim() } : null;
    return { text: `Matched ${typed} to “${found.value}”.${shared}` };
  }
  if (found.status === 'ambiguous') return { text: `Several labels match ${typed}. Their rows are all listed; choose one to narrow:`, offer: true };
  if (found.status === 'suggestions' && !(search.strict && literal)) {
    return { text: `${literal ? `No ${name} ${verb} ${typed}.` : `No exact match for ${typed}.`} Did you mean:`, offer: true };
  }
  if (found.method === 'filtered_out') return { text: `${typed} is not among the rows the global filters leave.` };
  const skipped = found.method === 'fuzzy_skipped' ? ' Spelling suggestions need a column with 10,000 distinct labels or fewer.' : '';
  return { text: `${literal ? `No ${name} ${verb} ${typed}.` : `No credible match for ${typed} in ${name}.`}${skipped}` };
}

export function RowsTab({ s }: { s: SessionPayload }) {
  const columns = s.overview.column_info;
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Awaited<ReturnType<typeof api.rows>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [column, setColumn] = useState(columns[0]?.name ?? '');
  const [value, setValue] = useState('');
  const [mode, setMode] = useState<Mode>('smart');
  const [strict, setStrict] = useState(false);
  const [search, setSearch] = useState<Query | undefined>();
  const identifiers = new Set(s.overview.kinds.identifier);
  const chosen = columns.find((c) => c.name === column);
  const searched = columns.find((c) => c.name === search?.column);

  const filtered = s.scope?.description ?? '';
  useEffect(() => setOffset(0), [filtered]);
  useEffect(() => {
    let active = true;
    setErr(null);
    setData(null);
    api.rows(s.session_id, offset, PAGE, search && { column: search.column, value: search.value, match: search.match })
      .then((d) => { if (active) setData(d); })
      .catch((e: ApiError) => { if (active) setErr(e.message); });
    return () => { active = false; };
  }, [s.session_id, offset, search, filtered]);

  const run = (next: Query | undefined) => { setOffset(0); setSearch(next); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    run({ column, value, strict, match: strict && mode === 'smart' ? 'eq' : mode });
  };
  const choose = (label: string) => {
    setValue(label);
    run({ column: search!.column, value: label, strict, match: 'eq' });
  };
  const note = search && data?.resolution ? explain(search, data.resolution, searched) : null;

  return (
    <div className="space-y-4">
      <div className="plate p-4 sm:p-5">
        <p className="mb-3 flex items-center gap-2 text-sm text-ink-soft">
          <Search aria-hidden className="h-4 w-4 shrink-0 text-signal" />
          Search {s.scope ? 'the rows left by the global filters' : 'every uploaded row'}. Matches also reads partial names, word
          order and small typing slips.
        </p>
        <form className="flex flex-wrap items-end gap-2.5" onSubmit={submit}>
          <label className="text-sm font-semibold text-ink">
            Column
            <select aria-label="Search column" className="input mt-1 block min-w-[10rem] max-w-full" value={column} onChange={(e) => setColumn(e.target.value)}>
              {columns.map((c) => <option key={c.name}>{c.name}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">
            Match
            <select aria-label="Search matching" className="input mt-1 block" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
              {MODES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <label className="min-w-[12rem] flex-1 text-sm font-semibold text-ink">
            Value
            <input aria-label="Search value" className="input mt-1 block w-full" maxLength={500} value={value} onChange={(e) => setValue(e.target.value)} placeholder="Type a name, label or code" />
          </label>
          <button className="btn-primary" type="submit" disabled={!value.trim()}>Search all rows</button>
          <button className="btn-secondary" type="button" onClick={() => { run(undefined); setValue(''); }}>Clear search</button>
        </form>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-soft">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={strict} onChange={(e) => setStrict(e.target.checked)} /> Exact text only (no close matches)
          </label>
          {chosen && EXACT_ONLY.includes(chosen.kind) && <span>{chosen.name} is an exact column: nothing close is substituted.</span>}
        </div>
      </div>

      {err && <ErrorNote>{err}</ErrorNote>}
      {!err && !data && <Spinner />}
      {data && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-obsidian px-4 py-2.5 text-sm text-white/85">
            <p role="status">
              Searched all <strong className="font-mono text-white">{data.rows_searched.toLocaleString()}</strong> rows;{' '}
              <strong className="font-mono text-teal-300">{data.total.toLocaleString()}</strong> matching records.
            </p>
            <div className="flex items-center gap-2">
              <button className="btn-dark py-1 text-xs" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
              <span className="font-mono text-xs text-white/75">
                Rows {data.total ? offset + 1 : 0}–{Math.min(offset + PAGE, data.total)} of {data.total.toLocaleString()}
              </span>
              <button className="btn-dark py-1 text-xs" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </div>
          </div>
          {note && <div role="status" className="rounded-xl border border-accent/35 bg-accent-soft/60 px-4 py-2.5 text-sm text-ink">
            <p>{note.text}</p>
            {note.offer && <div className="mt-2 flex flex-wrap items-center gap-2">
              {data.resolution!.candidates.map((label) => <button key={label} type="button" className="btn-secondary py-1 text-xs" onClick={() => choose(label)}>{label}</button>)}
              {data.resolution!.labels && <span className="text-xs text-ink-soft">and {data.resolution!.labels - data.resolution!.candidates.length} more labels</span>}
            </div>}
          </div>}
          {data.total > 0 && <DataTable
            rows={data.rows as Row[]}
            maxHeight={560}
            columns={data.columns.map((c) => ({
              key: c, label: c, format: (v: Cell) => identifiers.has(c) ? formatResultValue(v, true) : fmt(v),
            }))}
          />}
        </>
      )}
    </div>
  );
}
