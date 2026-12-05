import { DragEvent, KeyboardEvent, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import {
  Upload, FileWarning, Trash2, AlertTriangle, Info, Clock,
  Database, BarChart3, MessageSquareText, FileSpreadsheet, Layers,
} from 'lucide-react';
import { api, ApiError, Health, ResultsChange, SessionPayload } from './api';
import { ChartBuilder } from './ChartBuilder';
import { Chat } from './Chat';
import { FilterBar } from './Filters';
import { ReportsTab } from './Reports';
import { forgetSessionState, remember, useSessionState, useStillWanted } from './sessionState';
import { SavedWorkspaces } from './Workspaces';
import { fmt, formatBytes } from './ResultView';
import { Attribution, ColumnNotes, PublicLibrary } from './Library';
import { RowsTab } from './Rows';
import { EDAgentErrorPanel, EDAgentHeader, EDAgentLoadingPanel } from './EDAgentStatus';
import {
  ensureEDAgentWarmup, getCachedSession, getCachedSessionAgeMs,
  getWarmupSnapshot, retryEDAgentWarmup, setCachedSession, subscribeWarmup,
} from './warmup';
import { Badge, Callout, DataTable, Disclosure, ErrorNote, Segmented, Spinner } from '../components/ui';
import type { Cell, Row } from '../lib/data';

const SESSION_KEY = 'edagent.session';
const DATASET_KEY = 'edagent.dataset'; // the catalogue id of the open public dataset, to reopen it after expiry
type Tab = 'overview' | 'quality' | 'rows' | 'charts' | 'chat' | 'reports';

/** The sections of a session as tabs: Tab reaches the selected one, and the arrow keys, Home and End move between them. */
function SectionTabs({ options, value, onChange }: { options: { value: Tab; label: string }[]; value: Tab; onChange: (tab: Tab) => void }) {
  const move = (e: KeyboardEvent, at: number) => {
    const to = ({ ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: options.length - 1 } as Record<string, number>)[e.key];
    if (to === undefined) return;
    e.preventDefault();
    const next = options[(to + options.length) % options.length].value;
    onChange(next);
    document.getElementById(`edagent-tab-${next}`)?.focus();
  };
  return (
    <div role="tablist" aria-label="EDAgent sections" className="inline-flex flex-wrap gap-1 rounded-2xl border border-ink/15 bg-paper-well p-1">
      {options.map((o, at) => (
        <button key={o.value} id={`edagent-tab-${o.value}`} type="button" role="tab" aria-selected={value === o.value}
          aria-controls="edagent-panel" tabIndex={value === o.value ? 0 : -1} onClick={() => onChange(o.value)} onKeyDown={(e) => move(e, at)}
          className={`rounded-full px-3.5 py-1 text-xs font-semibold tracking-tight sm:text-sm ${
            value === o.value ? 'bg-obsidian text-white shadow-sm' : 'text-ink-soft hover:bg-white hover:text-ink'}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

function readStored(key: string) {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}
function store(key: string, value: string | null) {
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
  } catch {
    /* storage unavailable: session lasts for this page view only */
  }
}
const readSid = () => readStored(SESSION_KEY);
const writeSid = (v: string | null) => store(SESSION_KEY, v);

const memoryLabel = (o: SessionPayload['overview']) => formatBytes(o.memory_bytes ?? o.memory_mb * 1e6);

type Start = 'upload' | 'library';

/** The two ways to begin: your own file, or a dataset from the library. */
function UploadPanel({ health, onLoaded }: { health: Health; onLoaded: (s: SessionPayload, file?: File) => void }) {
  const [start, setStart] = useState<Start>('upload');
  const [browsed, setBrowsed] = useState(false); // the library stays mounted once opened, so a load survives switching back
  const wanted = useStillWanted();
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
      return setError(`The file is ${(file.size / 1048576).toFixed(1)} MB; the limit is ${L.max_upload_mb} MB. Keep only the columns and rows you need, then upload that extract.`);
    }
    setBusy(true);
    try {
      const opened = await api.upload(file);
      if (wanted(opened)) onLoaded(opened, file);
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const choose = (next: Start) => { setBrowsed(true); setStart(next); };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files?.[0];
    if (f) send(f);
  };

  return (
    <div className="space-y-5">
      <Segmented<Start> label="How to start" value={start} onChange={choose}
        options={[{ value: 'upload', label: 'Upload your dataset' }, { value: 'library', label: 'Explore public datasets' }]} />

      {(browsed || start === 'library') && <div hidden={start !== 'library'}><PublicLibrary onLoaded={onLoaded} /></div>}
      <div hidden={start !== 'upload'} className="space-y-5">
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
          <button type="button" className="btn-secondary" disabled={busy} onClick={() => choose('library')}>No file? Explore public datasets</button>
        </div>
        {busy && <div className="mt-4 flex justify-center"><Spinner label="Reading and checking the file. A large one, especially Excel, can take a few minutes on the free server…" /></div>}
      </div>

      {error && <ErrorNote><FileWarning aria-hidden className="mr-1.5 inline h-4 w-4" />{error}</ErrorNote>}
      </div>

      <SavedWorkspaces onResumed={onLoaded} />

      <Callout kind="note" title="Privacy and retention">
        Your parsed data is held only in the EDAgent server’s memory for this session — it is not saved to a database or permanent storage
        (the upload is buffered transiently while it is received), and it is not combined with the crash research data. Public datasets are
        handled the same way. A session is deleted after {L.session_ttl_minutes} minutes without activity, when you choose “Delete session”, or
        on memory-pressure eviction or when the server restarts. Nothing is kept in your browser unless you choose “Save a copy” under Reports. When you enable AI planning, questions that need AI and the dataset’s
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
  const source = s.source;
  const selectedColumn = o.column_info.find((c) => c.name === roleColumn);
  const tiles: [string, string][] = [
    ['Rows', o.rows.toLocaleString()],
    ['Columns', String(o.columns)],
    ['Duplicate rows', o.duplicate_rows.toLocaleString()],
    ['Complete rows', `${o.complete_rows.toLocaleString()} (${o.rows ? ((100 * o.complete_rows) / o.rows).toFixed(1) : '0.0'}%)`],
    ['Missing cells', o.missing_cells.toLocaleString()],
  ];
  return (
    <div className="space-y-5">
      <div className="grid gap-3.5 sm:grid-cols-3 lg:grid-cols-5">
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
      {!!s.highlights?.length && <section className="card p-4 text-sm" aria-labelledby="dataset-highlights">
        <h3 id="dataset-highlights" className="mb-2 font-semibold text-ink">What stands out</h3>
        <ul className="list-disc space-y-1 pl-5 text-ink-soft">{s.highlights.map((note) => <li key={note}>{note}</li>)}</ul>
      </section>}
      {source && <Disclosure summary={`About this dataset: ${source.title}`}>
        <div className="space-y-3">
          <p className="text-ink-soft">{source.description} {source.variant}.</p>
          <ColumnNotes notes={source.column_notes} />
          <Attribution source={source} />
        </div>
      </Disclosure>}
      <DataTable
        rows={o.column_info as unknown as Row[]}
        maxHeight={520}
        columns={[
          { key: 'name', label: 'Column', format: (v) => <span className="font-semibold text-ink">{String(v)}</span> },
          { key: 'kind', label: 'Data type' },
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
              return '–';
            },
          },
        ]}
      />
      <Disclosure summary="Review import audit and column roles">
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
        </div>
      )}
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
        {selectedColumn && <p className="mt-2 text-sm text-ink-soft">
          {selectedColumn.role} · {selectedColumn.role_reason} · {selectedColumn.dtype}
          {selectedColumn.derived_from && ` · ${selectedColumn.derived_from.operation} of ${selectedColumn.derived_from.parts.join(', ')}`}
        </p>}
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

export function EDAgentPage() {
  const warmup = useSyncExternalStore(subscribeWarmup, getWarmupSnapshot, getWarmupSnapshot);
  const health = warmup.health;
  const healthErr = warmup.status === 'error' ? (warmup.error ?? 'The EDAgent server could not be reached.') : null;
  const [session, setSession] = useState<SessionPayload | null>(() => getCachedSession(readSid()));
  const [restoring, setRestoring] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [sessionError, setSessionError] = useState('');
  const [expired, setExpired] = useState(false);
  const [reopening, setReopening] = useState(false);
  const [tab, setTab] = useSessionState<Tab>(session?.session_id ?? '', 'tab', 'overview');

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

  const loaded = (s: SessionPayload, file?: File) => {
    if (file) remember(s.session_id, 'upload', file); // kept in memory in case the user asks to save a copy
    store(DATASET_KEY, s.source?.id ?? null);
    writeSid(s.session_id);
    setCachedSession(s);
    setExpired(false);
    setSessionError('');
    setSession(s);
  };
  const update = (next: SessionPayload) => { setCachedSession(next); setSession(next); };
  const onResults: ResultsChange = (change) => {
    const sid = session?.session_id;
    const latest = getCachedSession(sid ?? null); // newer than this render if a slow request is finishing
    if (!latest) return;
    const next = { ...latest, results: change(latest.results) };
    setCachedSession(next);
    setSession((current) => (current?.session_id === sid ? next : current));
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
    if (session) forgetSessionState(session.session_id);
    store(DATASET_KEY, null);
    writeSid(null);
    setCachedSession(null);
    setSession(null);
  };

  // A public dataset can be loaded again with one click, without any file.
  const reopen = async (id: string) => {
    setReopening(true);
    setSessionError('');
    try {
      const opened = await api.openDataset(id);
      if (readSid()) void api.remove(opened.session_id).catch(() => { /* it expires on its own */ }); // something else was opened meanwhile
      else loaded(opened);
    } catch (err) {
      setSessionError((err as ApiError).message);
    } finally {
      setReopening(false);
    }
  };
  const lastDataset = expired ? readStored(DATASET_KEY) : null;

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
      <EDAgentHeader health={health} compact={!!session} />

      <div className={`mx-auto max-w-7xl px-4 lg:px-8 ${session ? 'py-4' : 'py-8'}`}>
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
                Sessions are kept for {health.limits.session_ttl_minutes} minutes without activity and are cleared when the server restarts.
                {lastDataset ? ' Open the public dataset again to continue,' : ' Upload the file again to continue,'} or resume a copy you
                saved on this device. Other charts and answers are no longer available unless you exported them.
                {lastDataset && <span className="mt-2 block"><button type="button" className="btn-primary py-1.5" disabled={reopening}
                  onClick={() => reopen(lastDataset)}>{reopening ? 'Loading…' : 'Open the same public dataset again'}</button></span>}
              </Callout>
            )}
            <UploadPanel health={health} onLoaded={loaded} />
          </div>
        ) : (
          <div className="space-y-3">
            {sessionError && <ErrorNote>{sessionError}</ErrorNote>}
            {session.warning && <Callout kind="caution" title="Please check">{session.warning}</Callout>}
            {/* Active session bar */}
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-obsidian-border bg-obsidian px-3.5 py-2.5 text-white shadow-elevated">
              <div className="flex min-w-0 items-center gap-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent text-white">
                  <FileSpreadsheet aria-hidden className="h-4 w-4" />
                </span>
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="break-all font-serif text-base font-semibold text-white">{session.filename}</span>
                    <span className="rounded-full bg-white/15 px-2 py-0.5 font-mono text-[0.68rem] text-teal-200">{session.format}</span>
                  </p>
                  <p className="flex flex-wrap items-center gap-x-1 text-xs text-white/70">
                    {session.overview.rows.toLocaleString()} rows × {session.overview.columns} columns
                    {session.details?.sheet ? ` · sheet “${String(session.details.sheet)}”` : ''}
                    <Clock aria-hidden className="ml-1 h-3 w-3" /> expires after {session.ttl_minutes} idle minutes
                  </p>
                  {session.source && <p className="break-words text-xs text-white/70">
                    Public dataset: {session.source.page
                      ? <a className="underline underline-offset-2 hover:text-white" href={session.source.page} target="_blank" rel="noopener noreferrer">{session.source.title}</a>
                      : session.source.title} · {session.source.licence}
                  </p>}
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn-dark px-3 py-1.5 text-xs" onClick={() => close(false)}>Change dataset</button>
                <button type="button" className="btn-primary px-3 py-1.5 text-xs" onClick={() => close(true)}>
                  <Trash2 aria-hidden className="h-3.5 w-3.5" /> Delete session
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <SectionTabs
                value={tab}
                onChange={setTab}
                options={[
                  { value: 'overview', label: 'Overview' },
                  { value: 'quality', label: `Quality (${session.overview.warnings.length})` },
                  { value: 'rows', label: 'Rows' },
                  { value: 'charts', label: 'Visualise' },
                  { value: 'chat', label: 'Chat' },
                  { value: 'reports', label: 'Reports' },
                ]}
              />
              <div className="hidden items-center gap-4 font-mono text-xs text-ink-faint md:flex">
                <span className="flex items-center gap-1"><Database aria-hidden className="h-3.5 w-3.5 text-accent" /> {memoryLabel(session.overview)} RAM</span>
                <span className="flex items-center gap-1"><Layers aria-hidden className="h-3.5 w-3.5 text-signal" /> {session.results.length} saved result{session.results.length === 1 ? '' : 's'}</span>
                <span className="flex items-center gap-1"><BarChart3 aria-hidden className="h-3.5 w-3.5" /> Server-aggregated</span>
                <span className="flex items-center gap-1"><MessageSquareText aria-hidden className="h-3.5 w-3.5" /> Grounded</span>
              </div>
            </div>

            <div id="edagent-panel" role="tabpanel" aria-labelledby={`edagent-tab-${tab}`} className={tab === 'chat' ? 'space-y-3' : 'space-y-5'}>
              {tab !== 'overview' && tab !== 'quality' && <FilterBar session={session} onUpdate={update} />}
              {tab === 'overview' && <OverviewTab s={session} onUpdate={update} />}
              {tab === 'quality' && <QualityTab s={session} />}
              {tab === 'rows' && <RowsTab s={session} />}
              {tab === 'charts' && <ChartBuilder session={session} onResultsChange={onResults} />}
              {tab === 'chat' && <Chat key={session.session_id} session={session} health={health} onResultsChange={onResults} />}
              {tab === 'reports' && <ReportsTab s={session} onDelete={() => close(true)} />}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
