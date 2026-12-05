/** Row filters: one editor shared by the session-wide filter bar and the chart builder. */
import { useState } from 'react';
import { Filter as FilterIcon, Plus, X } from 'lucide-react';
import { api, ApiError, ColumnInfo, Filter, SessionPayload } from './api';
import { ErrorNote } from '../components/ui';

export interface Condition { column: string; op: string; text: string; exact?: boolean }

const TEXT_OPS: [string, string][] = [['eq', 'is'], ['ne', 'is not'], ['contains', 'contains'], ['starts_with', 'starts with'], ['in', 'is one of']];
const ORDER_OPS: [string, string][] = [['eq', '='], ['ne', '≠'], ['gt', '>'], ['gte', '≥'], ['lt', '<'], ['lte', '≤']];
const EMPTY_OPS: [string, string][] = [['is_null', 'is missing'], ['not_null', 'is present']];

const opsFor = (c?: ColumnInfo) => [
  ...(c?.kind === 'numeric' || c?.kind === 'datetime' ? ORDER_OPS : c?.kind === 'boolean' ? TEXT_OPS.slice(0, 2) : TEXT_OPS),
  ...EMPTY_OPS,
];

export const fromFilters = (filters: Filter[]): Condition[] => filters.map((f) => ({
  column: f.column, op: f.op, exact: f.exact, text: Array.isArray(f.value) ? f.value.join(', ') : f.value === undefined ? '' : String(f.value),
}));

/**
 * Complete conditions as API filters; unfinished rows are ignored. The server validates every value.
 * `exact` stops the server reading a close spelling. It is already set on a condition whose label was
 * settled on earlier, and `strict` sets it on all of them.
 */
export function toFilters(conditions: Condition[], columns: ColumnInfo[], strict = false): Filter[] {
  return conditions.flatMap((c) => {
    if (c.op === 'is_null' || c.op === 'not_null') return [{ column: c.column, op: c.op }];
    const text = c.text.trim();
    if (!text) return [];
    const numeric = columns.find((k) => k.name === c.column)?.kind === 'numeric';
    const read = (v: string): string | number => (numeric && v !== '' && Number.isSafeInteger(Number(v)) || numeric && /^-?\d*\.\d+$/.test(v) ? Number(v) : v);
    const value = c.op === 'in' ? text.split(',').map((v) => read(v.trim())).filter((v) => v !== '') : read(text);
    return [{ column: c.column, op: c.op, value, ...(strict || c.exact ? { exact: true } : {}) }];
  });
}

/** A refused filter request: either a choice between labels, applied with one click, or a plain error. */
export function FilterError({ error, disabled, onPick }: { error: ApiError; disabled?: boolean; onPick: (filters: Filter[]) => void }) {
  if (!error.choices.length) return <ErrorNote>{error.message}</ErrorNote>;
  return (
    <div role="alert" className="rounded-xl border border-accent/40 bg-accent-soft/60 px-4 py-3 text-sm">
      <p className="font-semibold text-ink">{error.message}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {error.choices.map((choice) => <button key={choice.label} type="button" className="btn-secondary py-1 text-xs"
          disabled={disabled} onClick={() => onPick(choice.filters)}>{choice.label}</button>)}
      </div>
    </div>
  );
}

export function FilterEditor({ columns, conditions, onChange, strict, onStrict, idPrefix }: {
  columns: ColumnInfo[]; conditions: Condition[]; onChange: (next: Condition[]) => void;
  strict: boolean; onStrict: (strict: boolean) => void; idPrefix: string;
}) {
  // An edited condition is read afresh, so it drops any exact flag it carried.
  const update = (i: number, change: Partial<Condition>) => onChange(conditions.map((c, j) => (j === i ? { ...c, exact: false, ...change } : c)));
  return (
    <div className="space-y-2">
      {conditions.map((c, i) => {
        const info = columns.find((k) => k.name === c.column);
        const choices = info?.kind === 'boolean' ? ['true', 'false'] : (info?.top_values ?? []).map((t) => String(t.value));
        const list = `${idPrefix}-values-${i}`;
        return (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <select aria-label={`Filter ${i + 1} column`} className="input min-w-0 max-w-full" value={c.column}
              onChange={(e) => update(i, { column: e.target.value, op: 'eq', text: '' })}>
              {columns.map((k) => <option key={k.name}>{k.name}</option>)}
            </select>
            <select aria-label={`Filter ${i + 1} condition`} className="input" value={c.op} onChange={(e) => update(i, { op: e.target.value })}>
              {opsFor(info).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
            {c.op !== 'is_null' && c.op !== 'not_null' && (
              <>
                <input aria-label={`Filter ${i + 1} value`} className="input min-w-0 flex-1 basis-32" list={choices.length ? list : undefined}
                  maxLength={500} value={c.text} placeholder={c.op === 'in' ? 'value, value' : info?.kind === 'datetime' ? 'YYYY-MM-DD' : 'value'}
                  onChange={(e) => update(i, { text: e.target.value })} />
                {choices.length > 0 && <datalist id={list}>{choices.map((v) => <option key={v} value={v} />)}</datalist>}
              </>
            )}
            <button type="button" className="btn-secondary px-2.5 py-1.5" aria-label={`Remove filter ${i + 1}`}
              onClick={() => onChange(conditions.filter((_, j) => j !== i))}><X aria-hidden className="h-4 w-4" /></button>
          </div>
        );
      })}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {conditions.length < 10 && (
          <button type="button" className="btn-secondary py-1.5 text-xs" onClick={() => onChange([...conditions, { column: columns[0]?.name ?? '', op: 'eq', text: '' }])}>
            <Plus aria-hidden className="h-3.5 w-3.5" /> Add condition
          </button>
        )}
        {conditions.length > 0 && (
          <label className="flex items-center gap-1.5 text-xs text-ink-soft">
            <input type="checkbox" checked={strict} onChange={(e) => onStrict(e.target.checked)} /> Exact text only (never read a close spelling)
          </label>
        )}
      </div>
    </div>
  );
}

/** Filters that apply to Rows, Visualise, Chat and reports, with the number of rows they leave. */
export function FilterBar({ session, onUpdate }: { session: SessionPayload; onUpdate: (next: SessionPayload) => void }) {
  const columns = session.overview.column_info;
  const scope = session.scope;
  const [open, setOpen] = useState(false);
  const [conditions, setConditions] = useState<Condition[]>([]);
  const [mode, setMode] = useState<'all' | 'any'>('all');
  const [strict, setStrict] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const edit = () => {
    setConditions(scope ? fromFilters(scope.filters) : [{ column: columns[0]?.name ?? '', op: 'eq', text: '' }]);
    setMode(scope?.mode ?? 'all');
    setError(null);
    setOpen(true);
  };
  const apply = async (filters: Filter[]) => {
    setBusy(true);
    setError(null);
    try {
      onUpdate(await api.filters(session.session_id, filters, mode));
      setOpen(false);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Global filters" className={`rounded-xl border px-4 py-3 text-sm ${scope ? 'border-accent bg-accent-soft/60' : 'border-paper-line bg-white'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex min-w-0 items-center gap-2" role="status">
          <FilterIcon aria-hidden className="h-4 w-4 shrink-0 text-accent" />
          {scope
            ? <span className="min-w-0 break-words text-ink"><strong>Filtered:</strong> {scope.description} · {scope.rows.toLocaleString()} of {scope.total_rows.toLocaleString()} rows</span>
            : <span className="text-ink-soft">All {session.overview.rows.toLocaleString()} rows are included.</span>}
        </p>
        <div className="flex gap-2">
          <button type="button" className="btn-secondary py-1 text-xs" aria-expanded={open} onClick={() => (open ? setOpen(false) : edit())}>
            {open ? 'Close' : scope ? 'Edit filters' : 'Filter rows'}
          </button>
          {scope && <button type="button" className="btn-secondary py-1 text-xs" disabled={busy} onClick={() => apply([])}>Clear</button>}
        </div>
      </div>
      {!!scope?.notes.length && <ul className="mt-1 text-xs text-ink-soft">{scope.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
      {open && (
        <div className="mt-3 space-y-2.5 border-t border-paper-line pt-3">
          <p className="text-xs text-ink-soft">These apply to Rows, Visualise, Chat and reports. The uploaded data is not changed.</p>
          <FilterEditor columns={columns} conditions={conditions} onChange={setConditions} strict={strict} onStrict={setStrict} idPrefix="global" />
          <div className="flex flex-wrap items-center gap-3">
            {conditions.length > 1 && (
              <label className="flex items-center gap-1.5">Rows must match
                <select className="input py-1" value={mode} onChange={(e) => setMode(e.target.value as 'all' | 'any')}>
                  <option value="all">every condition</option>
                  <option value="any">any condition</option>
                </select>
              </label>
            )}
            <button type="button" className="btn-primary py-1.5" disabled={busy} onClick={() => apply(toFilters(conditions, columns, strict))}>
              {busy ? 'Applying…' : 'Apply filters'}
            </button>
          </div>
        </div>
      )}
      {error && <div className="mt-2"><FilterError error={error} disabled={busy}
        onPick={(filters) => { setConditions(fromFilters(filters)); apply(filters); }} /></div>}
    </section>
  );
}
