import { DragEvent, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import {
  Upload, FileWarning, Download, Trash2, AlertTriangle, Info, Clock,
  Database, Search, BarChart3, MessageSquareText, FileSpreadsheet, Layers,
} from 'lucide-react';
import { api, ApiError, Health, SessionPayload } from './api';
import { ChartBuilder } from './ChartBuilder';
import { Chat } from './Chat';
import { FilterBar } from './Filters';
import { formatResultValue } from './ResultView';
import { EDAgentErrorPanel, EDAgentHeader, EDAgentLoadingPanel } from './EDAgentStatus';
import {
  ensureEDAgentWarmup, getCachedSession, getCachedSessionAgeMs,
  getWarmupSnapshot, retryEDAgentWarmup, setCachedSession, subscribeWarmup,
} from './warmup';
import { Badge, Callout, DataTable, Disclosure, ErrorNote, Segmented, Spinner } from '../components/ui';
import type { Cell, Row } from '../lib/data';

const SESSION_KEY = 'edagent.session';
const DEMO_CSV = `Name,Record ID,Quiz,Project,Total,Section,Date
Maya Avani Rao,0001,8,19,27,North,2026-01-12
Noah Kai Park,0002,6,17,23,South,2026-01-12
Julia Rose Lima,0003,8,19,27,North,2026-02-12
Sam Ellis Chen,0004,9,23,32,South,2026-02-12
Isaac Elio Cruz,0005,,16,,North,2026-03-12
`;
type Tab = 'overview' | 'quality' | 'rows' | 'charts' | 'chat' | 'export';

function readSid() {
  try {
    return sessionStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}
function writeSid(v: string | null) {
  try {
    if (v) sessionStorage.setItem(SESSION_KEY, v);
    else sessionStorage.removeItem(SESSION_KEY);
  } catch {
    /* storage unavailable: session lasts for this page view only */
  }
}

const fmt = (v: unknown) =>
  v === null || v === undefined
    ? '–'
    : typeof v === 'number'
      ? (Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumSignificantDigits: 4 }))
      : String(v);

const memoryLabel = (o: SessionPayload['overview']) => {
  const bytes = o.memory_bytes ?? o.memory_mb * 1e6;
  return bytes < 1000 ? `${bytes} B` : bytes < 1e6 ? `${(bytes / 1000).toFixed(1)} KB` : `${(bytes / 1e6).toFixed(2)} MB`;
};

function UploadPanel({ health, onLoaded }: { health: Health; onLoaded: (s: SessionPayload) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const L = health.limits;
  const accept = L.supported_extensions.join(',');

  const send = async (file: File) => {
    setError(null);
    const ext = file.name.match(/\.[^.]+$/)?.[0]?.toLowerCase() ?? '';
    if (!L.supported_extensions.includes(ext)) {
      return setError(`“${ext || 'no extension'}” files are not supported. Use ${L.supported_extensions.join(', ')}.`);
    }
    if (file.size > L.max_upload_mb * 1024 * 1024) {
      return setError(`The file is ${(file.size / 1048576).toFixed(1)} MB; the limit is ${L.max_upload_mb} MB.`);
    }
    setBusy(true);
    try {
      onLoaded(await api.upload(file));
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files?.[0];
    if (f) send(f);
  };

  return (
    <div className="space-y-6">
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={`rounded-2xl border-2 border-dashed p-10 text-center transition-all sm:p-14 ${
          drag
            ? 'border-accent bg-accent-soft/75 shadow-elevated'
            : 'border-ink/25 bg-white shadow-card hover:border-ink/50'
        }`}
      >
        <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-obsidian text-teal-300 shadow-card">
          <Upload aria-hidden className="h-7 w-7" />
        </div>
        <div className="mt-5 space-y-2">
          <p className="font-serif text-2xl font-semibold text-ink">Drop a data file here, or choose one</p>
          <p className="mx-auto max-w-xl text-sm leading-relaxed text-ink-soft">
            Supported: <strong>CSV</strong>, <strong>TSV / delimited .txt</strong>, <strong>JSON</strong> (array of records, or an object of columns),
            <strong> JSON Lines</strong> and <strong>Excel .xlsx</strong> (first sheet by default). Up to {L.max_upload_mb} MB,
            {` ${L.max_rows.toLocaleString()}`} rows and {L.max_columns} columns. URLs, databases and other formats are not supported.
          </p>
        </div>
        <div className="mt-5 flex flex-wrap justify-center gap-1.5">
          {L.supported_extensions.map((ext) => (
            <span key={ext} className="rounded-full border border-ink/15 bg-paper px-3 py-0.5 font-mono text-xs font-medium text-ink">
              {ext}
            </span>
          ))}
        </div>
        <input
          ref={input}
          type="file"
          accept={accept}
          className="sr-only"
          id="edagent-file"
          onChange={(e) => e.target.files?.[0] && send(e.target.files[0])}
        />
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          <label htmlFor="edagent-file" className="btn-primary cursor-pointer px-6 py-2.5">
            {busy ? 'Uploading and profiling…' : 'Choose file'}
          </label>
          <button type="button" className="btn-secondary" disabled={busy}
            onClick={() => send(new File([DEMO_CSV], 'assessment-demo.csv', { type: 'text/csv' }))}>Try sample dataset</button>
        </div>
        {busy && <div className="mt-4 flex justify-center"><Spinner label="Parsing, profiling and checking quality…" /></div>}
      </div>

      {error && <ErrorNote><FileWarning aria-hidden className="mr-1.5 inline h-4 w-4" />{error}</ErrorNote>}

      <Callout kind="note" title="Privacy and retention">
        Your parsed data is held only in the EDAgent server’s memory for this session — it is not saved to a database or permanent storage
        (the upload is buffered transiently while it is received), and it is not combined with the crash research data. A session is deleted after {L.session_ttl_minutes} minutes without activity, when you choose “Delete session”, or
        on memory-pressure eviction or when the server restarts. When you enable AI planning, questions that need AI and the dataset’s
        column names and roles are shared with the selected provider.
      </Callout>
    </div>
  );
}

function OverviewTab({ s, onUpdate }: { s: SessionPayload; onUpdate: (next: SessionPayload) => void }) {
  const [roleColumn, setRoleColumn] = useState(s.overview.column_info[0]?.name ?? '');
  const [role, setRole] = useState('');
  const [roleError, setRoleError] = useState('');
  const [savingRole, setSavingRole] = useState(false);
  // Roles chosen earlier are sent again with every change, so one edit never undoes another.
  const chosenRoles = (): Record<string, string> => Object.fromEntries(
    s.overview.column_info.filter((c) => c.role_source === 'user').map((c) => [c.name, c.role ?? c.kind]),
  );
  const apply = async (roles: Record<string, string>, dateFormats?: Record<string, string>) => {
    setSavingRole(true);
    setRoleError('');
    try {
      onUpdate(await api.roles(s.session_id, roles, dateFormats));
    } catch (error) {
      setRoleError((error as ApiError).message);
    } finally {
      setSavingRole(false);
    }
  };
  const saveRole = () => {
    const roles = chosenRoles();
    if (role) roles[roleColumn] = role;
    else delete roles[roleColumn];
    return apply(roles);
  };
  const dateColumns = [...new Set([
    ...(((s.details.import_audit as { ambiguous_date_columns?: string[] } | undefined)?.ambiguous_date_columns) ?? []),
    ...Object.keys(s.date_formats ?? {}),
  ])];
  const setDateFormat = (column: string, order: string) => {
    const formats = { ...(s.date_formats ?? {}) };
    if (order) formats[column] = order;
    else delete formats[column];
    const roles = chosenRoles();
    if (!order && roles[column] === 'datetime') delete roles[column];
    return apply(roles, formats);
  };
  const o = s.overview;
  const tiles: [string, string][] = [
    ['Rows', o.rows.toLocaleString()],
    ['Columns', String(o.columns)],
    ['Duplicate rows', o.duplicate_rows.toLocaleString()],
    ['Complete rows', `${o.complete_rows.toLocaleString()} (${o.rows ? ((100 * o.complete_rows) / o.rows).toFixed(1) : '0.0'}%)`],
    ['Missing cells', o.missing_cells.toLocaleString()],
    ['In memory', memoryLabel(o)],
  ];
  return (
    <div className="space-y-5">
      <div className="grid gap-3.5 sm:grid-cols-3 lg:grid-cols-6">
        {tiles.map(([k, v]) => (
          <div key={k} className="card border-t-2 border-t-ink p-4">
            <p className="font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-ink-faint">{k}</p>
            <p className="mt-1.5 font-stat text-2xl font-bold leading-none text-ink tabular-nums sm:text-3xl">{v}</p>
          </div>
        ))}
      </div>
      {s.notes.length > 0 && (
        <div className="rounded-xl border border-accent/35 bg-accent-soft/60 px-4 py-3 text-sm text-ink-soft">
          <p className="mb-1 font-semibold text-ink">Ingestion notes</p>
          <ul className="list-disc space-y-0.5 pl-5">{s.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </div>
      )}
      {dateColumns.length > 0 && (
        <div className="card space-y-2.5 p-4 text-sm">
          <p className="font-semibold text-ink">Dates that could be read two ways</p>
          <p className="text-ink-soft">These were kept as text. Choose the order to analyse them as dates; the uploaded values are not changed.</p>
          <div className="flex flex-wrap gap-3">
            {dateColumns.map((column) => (
              <label key={column}>{column}
                <select className="input mt-1 block" value={s.date_formats?.[column] ?? ''} disabled={savingRole}
                  onChange={(e) => setDateFormat(column, e.target.value)}>
                  <option value="">Keep as text</option>
                  <option value="dmy">Day-Month-Year</option>
                  <option value="mdy">Month-Day-Year</option>
                  <option value="ymd">Year-Month-Day</option>
                </select>
              </label>
            ))}
          </div>
          {roleError && <ErrorNote>{roleError}</ErrorNote>}
        </div>
      )}
      <DataTable
        rows={o.column_info as unknown as Row[]}
        maxHeight={520}
        columns={[
          { key: 'name', label: 'Column', format: (v) => <span className="font-semibold text-ink">{String(v)}</span> },
          {
            key: 'role',
            label: 'Role and why',
            format: (v: Cell, r: Row) => {
              const c = r as unknown as SessionPayload['overview']['column_info'][number];
              return (
                <span className="block min-w-40">
                  <Badge tone="accent">{String(v ?? '–')}</Badge>
                  <span className="mt-0.5 block text-xs text-ink-faint">
                    {c.role_reason}{c.derived_from && ` · ${c.derived_from.operation} of ${c.derived_from.parts.join(', ')}`}
                  </span>
                </span>
              );
            },
          },
          { key: 'dtype', label: 'Storage', format: (v) => <code className="font-mono text-xs text-ink-soft">{String(v)}</code> },
          { key: 'missing_percent', label: 'Missing %', align: 'right', format: (v) => Number(v).toFixed(1) },
          { key: 'unique', label: 'Distinct', align: 'right', format: (v) => fmt(v) },
          {
            key: 'stats',
            label: 'Summary',
            format: (_v: Cell, r: Row) => {
              const c = r as unknown as SessionPayload['overview']['column_info'][number];
              if (c.kind === 'numeric' && c.stats) {
                return `mean ${fmt(c.stats.mean)} · median ${fmt(c.stats.median)} · min ${fmt(c.stats.min)} · max ${fmt(c.stats.max)}`;
              }
              if (c.kind === 'datetime' && c.stats) {
                return `${String(c.stats.min ?? '').slice(0, 10)} → ${String(c.stats.max ?? '').slice(0, 10)}`;
              }
              if (c.top_values?.length) {
                return 'top: ' + c.top_values.slice(0, 3).map((t) => `${String(t.value)} (${t.count.toLocaleString()})`).join(', ');
              }
              return (c.sample ?? []).slice(0, 2).map(String).join(', ');
            },
          },
        ]}
        footnote="Kinds are inferred automatically (numeric, categorical, datetime, boolean, free text, identifier) and decide which charts and statistics are offered."
      />
      <Disclosure summary="Review import audit and column roles">
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(s.details, null, 2)}</pre>
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="text-sm">Column
            <select aria-label="Column to edit" className="input mt-1 block max-w-full" value={roleColumn}
              onChange={(e) => {
                setRoleColumn(e.target.value);
                const info = o.column_info.find((c) => c.name === e.target.value);
                setRole(info?.role_source === 'user' ? info.role ?? info.kind : '');
              }}>
              {o.column_info.map((c) => <option key={c.name}>{c.name}</option>)}
            </select>
          </label>
          <label className="text-sm">Analytical role
            <select aria-label="Analytical role" className="input mt-1 block" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">Infer from upload</option>
              {['numeric', 'categorical', 'entity', 'identifier', 'text', 'datetime', 'boolean'].map((value) => <option key={value}>{value}</option>)}
            </select>
          </label>
          <button type="button" className="btn-secondary" disabled={savingRole || !roleColumn} onClick={saveRole}>
            {savingRole ? 'Saving…' : 'Apply role'}
          </button>
        </div>
        {roleError && <ErrorNote>{roleError}</ErrorNote>}
      </Disclosure>
    </div>
  );
}

function QualityTab({ s }: { s: SessionPayload }) {
  const w = s.overview.warnings;
  const warnCount = w.filter((x) => x.severity === 'warning').length;
  const infoCount = w.length - warnCount;
  const missing = [...s.overview.column_info].filter((c) => c.missing > 0).sort((a, b) => b.missing - a.missing);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={warnCount > 0 ? 'warn' : 'ok'}>{warnCount} warning{warnCount === 1 ? '' : 's'}</Badge>
        <Badge tone="neutral">{infoCount} informational note{infoCount === 1 ? '' : 's'}</Badge>
        <Badge tone="neutral">{missing.length} column{missing.length === 1 ? '' : 's'} with missing values</Badge>
      </div>

      {w.length === 0 ? (
        <div className="card p-5 text-sm text-ink-soft">No issues were flagged by the automatic checks.</div>
      ) : (
        <ul className="space-y-2.5">
          {w.map((x, i) => (
            <li
              key={i}
              className={`flex items-start gap-3 rounded-xl border border-l-4 px-4 py-3.5 text-sm shadow-sm ${
                x.severity === 'warning'
                  ? 'border-signal/35 border-l-signal bg-signal-soft/75 text-ink'
                  : 'border-paper-line border-l-accent bg-white text-ink-soft'
              }`}
            >
              {x.severity === 'warning'
                ? <AlertTriangle aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-signal" />
                : <Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent" />}
              <span><strong className="text-ink">{x.column ?? 'Dataset'}</strong> — {x.message}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="plate p-5 sm:p-6">
        <h3 className="mb-3 font-serif text-xl font-semibold text-ink">Missing values by column</h3>
        {missing.length === 0 ? (
          <p className="text-sm text-ink-soft">No missing values.</p>
        ) : (
          <DataTable
            rows={missing as unknown as Row[]}
            maxHeight={360}
            columns={[
              { key: 'name', label: 'Column', format: (v) => <span className="font-semibold text-ink">{String(v)}</span> },
              { key: 'missing', label: 'Missing', align: 'right', format: (v) => fmt(v) },
              {
                key: 'missing_percent',
                label: 'Missing %',
                align: 'right',
                format: (v) => {
                  const pct = Number(v);
                  return (
                    <span className="inline-flex items-center justify-end gap-2.5">
                      <span className="hidden h-2 w-24 overflow-hidden rounded-full bg-paper-well sm:inline-block" aria-hidden>
                        <span className="block h-full rounded-full bg-signal" style={{ width: `${Math.min(100, Math.max(3, pct))}%` }} />
                      </span>
                      <span className="font-mono text-xs tabular-nums">{pct.toFixed(2)}%</span>
                    </span>
                  );
                },
              },
            ]}
          />
        )}
      </div>

      <p className="text-xs text-ink-faint">
        Checks: duplicates, missingness (&gt; 20% / &gt; 50%), constant columns, likely identifiers, mixed numeric/text values, high cardinality and IQR outliers. Flags are prompts for review, not automatic corrections — nothing is changed in your data.
      </p>
    </div>
  );
}

function RowsTab({ s }: { s: SessionPayload }) {
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Awaited<ReturnType<typeof api.rows>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [column, setColumn] = useState(s.overview.column_info[0]?.name ?? '');
  const [value, setValue] = useState('');
  const [match, setMatch] = useState('smart');
  const [search, setSearch] = useState<{ column: string; value: string; match: string } | undefined>();
  const identifiers = new Set(s.overview.kinds.identifier);
  const limit = 50;

  const filtered = s.scope?.description ?? '';
  useEffect(() => setOffset(0), [filtered]);
  useEffect(() => {
    let active = true;
    setErr(null);
    setData(null);
    api.rows(s.session_id, offset, limit, search)
      .then((d) => { if (active) setData(d); })
      .catch((e: ApiError) => { if (active) setErr(e.message); });
    return () => { active = false; };
  }, [s.session_id, offset, search, filtered]);

  return (
    <div className="space-y-4">
      <div className="plate p-5">
        <p className="mb-3 flex items-center gap-2 text-sm text-ink-soft">
          <Search aria-hidden className="h-4 w-4 text-signal" />
          Search {s.scope ? 'the rows left by the global filters' : 'every uploaded row'}. Smart matching handles abbreviated names and suggests possible spelling corrections.
        </p>
        <form
          className="flex flex-wrap items-end gap-2.5"
          onSubmit={(e) => { e.preventDefault(); setOffset(0); setSearch({ column, value, match }); }}
        >
          <label className="text-sm font-semibold text-ink">
            Column
            <select aria-label="Search column" className="input mt-1 block min-w-[10rem]" value={column} onChange={(e) => setColumn(e.target.value)}>
              {s.overview.column_info.map((c) => <option key={c.name}>{c.name}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">
            Match
            <select aria-label="Search matching" className="input mt-1 block" value={match} onChange={(e) => setMatch(e.target.value)}>
              <option value="smart">Smart match</option>
              <option value="eq">Equals</option>
              <option value="contains">Contains</option>
              <option value="starts_with">Starts with</option>
            </select>
          </label>
          <label className="min-w-[12rem] flex-1 text-sm font-semibold text-ink">
            Value
            <input aria-label="Search value" className="input mt-1 block w-full" maxLength={500} value={value} onChange={(e) => setValue(e.target.value)} placeholder="Type value to match…" />
          </label>
          <button className="btn-primary" type="submit" disabled={!value.trim()}>Search all rows</button>
          <button className="btn-secondary" type="button" onClick={() => { setOffset(0); setSearch(undefined); setValue(''); }}>Clear search</button>
        </form>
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
              <button className="btn-dark py-1 text-xs" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Previous</button>
              <span className="font-mono text-xs text-white/75">
                Rows {data.total ? offset + 1 : 0}–{Math.min(offset + limit, data.total)} of {data.total.toLocaleString()}
              </span>
              <button className="btn-dark py-1 text-xs" disabled={offset + limit >= data.total} onClick={() => setOffset(offset + limit)}>Next</button>
            </div>
          </div>
          {data.resolution?.status === 'ambiguous' && <ErrorNote>Several labels match. Choose an exact label to narrow the search.</ErrorNote>}
          {data.resolution?.method === 'fuzzy_corrected' && <p role="status" className="text-sm text-ink-soft">
            Used the dataset label “{data.resolution.candidates[0]}” for “{search?.value}”.
          </p>}
          {data.resolution?.status === 'suggestions' && <div className="flex flex-wrap gap-2">
            {data.resolution.candidates.map((candidate) => <button key={candidate} type="button" className="btn-secondary"
              onClick={() => { setValue(candidate); setMatch('eq'); setOffset(0); setSearch({ column, value: candidate, match: 'eq' }); }}>{candidate}</button>)}
          </div>}
          <DataTable
            rows={data.rows as Row[]}
            maxHeight={560}
            columns={data.columns.map((c) => ({
              key: c, label: c, format: (v: Cell) => identifiers.has(c) ? formatResultValue(v, true) : fmt(v),
            }))}
          />
        </>
      )}
    </div>
  );
}

function ExportTab({ s, onDelete }: { s: SessionPayload; onDelete: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const download = async (kind: 'report.html' | 'results.json' | 'bundle.zip') => {
    setBusy(kind);
    setErr(null);
    try {
      const res = await fetch(api.exportUrl(s.session_id, kind));
      if (!res.ok) {
        const b = await res.json().catch(() => null);
        throw new Error(b?.error?.message ?? `Export failed (HTTP ${res.status}).`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `edagent_${s.filename.replace(/\.[^.]+$/, '')}_${kind}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const charts = s.results.filter((r) => r.kind === 'chart').length;
  const chats = s.results.filter((r) => r.kind === 'chat').length;
  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-ink/15 bg-paper-well px-4 py-3.5 text-sm text-ink-soft">
        Exports are generated from this session’s actual results: the dataset overview and quality checks,{' '}
        <strong className="text-ink">{charts} chart(s)</strong> and <strong className="text-ink">{chats} chat answer(s)</strong>.
        AI-written text is labelled separately from computed values.
      </div>
      <div className="grid gap-5 md:grid-cols-3">
        {([
          ['report.html', 'HTML report', 'Readable report with overview, quality checks, every chart (interactive when online) and its table.'],
          ['bundle.zip', 'ZIP bundle', 'The HTML report, results JSON, the column profile and every result table as CSV.'],
          ['results.json', 'Results JSON', 'Machine-readable overview, chart specifications, tables and chat answers.'],
        ] as const).map(([k, title, d]) => (
          <div key={k} className="plate flex flex-col p-5">
            <div className="flex items-center justify-between gap-2 border-b border-paper-line pb-3">
              <p className="font-serif text-xl font-semibold text-ink">{title}</p>
              <span className="rounded-full bg-obsidian px-2.5 py-0.5 font-mono text-xs text-white">.{k.split('.').pop()}</span>
            </div>
            <p className="mt-3 flex-1 text-sm leading-relaxed text-ink-soft">{d}</p>
            <button type="button" className="btn-primary mt-5 self-start" disabled={!!busy} onClick={() => download(k)}>
              <Download aria-hidden className="h-4 w-4" /> {busy === k ? 'Preparing…' : `Download ${k.split('.').pop()?.toUpperCase()}`}
            </button>
          </div>
        ))}
      </div>
      {err && <ErrorNote>{err}</ErrorNote>}
      <div className="rounded-xl border border-signal/35 bg-signal-soft/75 p-4">
        <button type="button" className="btn-secondary text-signal-dark" onClick={onDelete}>
          <Trash2 aria-hidden className="h-4 w-4" /> Delete session now
        </button>
        <p className="mt-1.5 text-xs text-ink-soft">Removes the uploaded data and all results from the server immediately.</p>
      </div>
    </div>
  );
}

export function EDAgentPage() {
  const warmup = useSyncExternalStore(subscribeWarmup, getWarmupSnapshot, getWarmupSnapshot);
  const health = warmup.health;
  const healthErr = warmup.status === 'error' ? (warmup.error ?? 'The EDAgent server could not be reached.') : null;
  const [session, setSession] = useState<SessionPayload | null>(() => getCachedSession(readSid()));
  const [restoring, setRestoring] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [sessionError, setSessionError] = useState('');
  const [expired, setExpired] = useState(false);
  const [tab, setTab] = useState<Tab>('overview');

  useEffect(() => {
    void ensureEDAgentWarmup();
  }, []);

  const sidToRestore = health && !session ? readSid() : null;
  const pendingRestore = Boolean(sidToRestore);

  useEffect(() => {
    if (!sidToRestore) return;
    let active = true;
    setRestoring(true);
    setSessionError('');
    api.session(sidToRestore)
      .then((s) => {
        if (!active) return;
        setCachedSession(s);
        setSession(s);
      })
      .catch((e: ApiError) => {
        if (!active) return;
        if (e.status === 404 && e.code === 'session_not_found') {
          setExpired(true);
          writeSid(null);
          setCachedSession(null);
        } else setSessionError(e.message);
      })
      .finally(() => {
        if (active) setRestoring(false);
      });
    return () => { active = false; };
  }, [sidToRestore, restoreAttempt]);

  // If returning to EDAgent with a memory-cached session after a pause, silently verify it is still live.
  useEffect(() => {
    if (!health || !session || getCachedSessionAgeMs() <= 60_000) return;
    let active = true;
    api.session(session.session_id)
      .then((s) => { if (active) setCachedSession(s); })
      .catch((e: ApiError) => {
        if (!active) return;
        if (e.status === 404) {
          writeSid(null);
          setCachedSession(null);
          setSession(null);
          setExpired(true);
        }
      });
    return () => { active = false; };
  }, [health, session]);

  const loaded = (s: SessionPayload) => {
    writeSid(s.session_id);
    setCachedSession(s);
    setExpired(false);
    setSessionError('');
    setSession(s);
    setTab('overview');
  };
  const update = (next: SessionPayload) => { setCachedSession(next); setSession(next); };
  const onResults = (results: SessionPayload['results']) => {
    if (!session) return;
    const next = { ...session, results };
    setCachedSession(next);
    setSession(next);
  };
  const close = async (remove: boolean) => {
    if (session && remove) {
      try {
        await api.remove(session.session_id);
      } catch (err) {
        setSessionError((err as ApiError).message);
        return;
      }
    }
    setSessionError('');
    writeSid(null);
    setCachedSession(null);
    setSession(null);
  };

  // Passive polling reconciles retained results without extending inactivity.
  useEffect(() => {
    if (!session) return;
    const t = setInterval(() => {
      api.session(session.session_id)
        .then((s) => {
          setCachedSession(s);
          setSession((previous) => previous?.session_id === s.session_id ? s : previous);
        })
        .catch((e: ApiError) => {
          if (e.status === 404 && e.code === 'session_not_found') {
            writeSid(null);
            setCachedSession(null);
            setSession(null);
            setExpired(true);
          }
        });
    }, 5 * 60 * 1000);
    return () => clearInterval(t);
  }, [session?.session_id]);

  return (
    <div>
      <EDAgentHeader health={health} />

      <div className="mx-auto max-w-7xl px-4 py-8 lg:px-8">
        {healthErr ? (
          <EDAgentErrorPanel
            message={healthErr}
            errorCode={warmup.errorCode}
            onRetry={() => { void retryEDAgentWarmup(); }}
          />
        ) : !health ? (
          <EDAgentLoadingPanel />
        ) : (restoring || pendingRestore) && !sessionError ? (
          <EDAgentLoadingPanel statusLabel="Restoring your session" />
        ) : !session ? (
          <div className="space-y-4">
            {sessionError && <div className="space-y-2">
              <ErrorNote>{sessionError}</ErrorNote>
              <button type="button" className="btn-secondary" onClick={() => setRestoreAttempt((n) => n + 1)}>Retry restoring session</button>
            </div>}
            {expired && (
              <Callout kind="caution" title="Your previous session has expired">
                Sessions are kept for {health.limits.session_ttl_minutes} minutes without activity and are cleared when the server restarts. Upload the
                file again to continue; earlier charts and answers are no longer available unless you exported them.
              </Callout>
            )}
            <UploadPanel health={health} onLoaded={loaded} />
          </div>
        ) : (
          <div className="space-y-6">
            {sessionError && <ErrorNote>{sessionError}</ErrorNote>}
            {/* Active session telemetry bar */}
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-obsidian-border bg-obsidian p-5 text-white shadow-elevated">
              <div className="flex items-start gap-3.5">
                <span className="mt-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent text-white">
                  <FileSpreadsheet aria-hidden className="h-5 w-5" />
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <p className="font-serif text-lg font-semibold text-white">{session.filename}</p>
                    <span className="rounded-full bg-white/15 px-2.5 py-0.5 font-mono text-[0.7rem] text-teal-200">{session.format}</span>
                  </div>
                  <p className="mt-0.5 text-sm text-white/80">
                    {session.overview.rows.toLocaleString()} rows × {session.overview.columns} columns
                    {session.details?.sheet ? ` · sheet “${String(session.details.sheet)}”` : ''}
                  </p>
                  <p className="mt-0.5 flex items-center gap-1 text-xs text-white/55">
                    <Clock aria-hidden className="h-3 w-3" /> Expires after {session.ttl_minutes} minutes of inactivity.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-2.5">
                <button type="button" className="btn-dark" onClick={() => close(false)}>Upload another file</button>
                <button type="button" className="btn-primary" onClick={() => close(true)}>
                  <Trash2 aria-hidden className="h-4 w-4" /> Delete session
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <Segmented<Tab>
                label="EDAgent sections"
                value={tab}
                onChange={setTab}
                options={[
                  { value: 'overview', label: 'Overview' },
                  { value: 'quality', label: `Quality (${session.overview.warnings.length})` },
                  { value: 'rows', label: 'Rows' },
                  { value: 'charts', label: 'Visualise' },
                  { value: 'chat', label: 'Chat' },
                  { value: 'export', label: 'Export' },
                ]}
              />
              <div className="hidden items-center gap-4 font-mono text-xs text-ink-faint md:flex">
                <span className="flex items-center gap-1"><Database aria-hidden className="h-3.5 w-3.5 text-accent" /> {memoryLabel(session.overview)} RAM</span>
                <span className="flex items-center gap-1"><Layers aria-hidden className="h-3.5 w-3.5 text-signal" /> {session.results.length} saved result{session.results.length === 1 ? '' : 's'}</span>
                <span className="flex items-center gap-1"><BarChart3 aria-hidden className="h-3.5 w-3.5" /> Server-aggregated</span>
                <span className="flex items-center gap-1"><MessageSquareText aria-hidden className="h-3.5 w-3.5" /> Grounded</span>
              </div>
            </div>

            {tab !== 'overview' && tab !== 'quality' && <FilterBar session={session} onUpdate={update} />}
            {tab === 'overview' && <OverviewTab s={session} onUpdate={update} />}
            {tab === 'quality' && <QualityTab s={session} />}
            {tab === 'rows' && <RowsTab s={session} />}
            {tab === 'charts' && <ChartBuilder session={session} onResultsChange={onResults} />}
            {tab === 'chat' && <Chat key={`${session.session_id}:${session.schema_version}`} session={session} health={health} onResultsChange={onResults} />}
            {tab === 'export' && <ExportTab s={session} onDelete={() => close(true)} />}
          </div>
        )}
      </div>
    </div>
  );
}
