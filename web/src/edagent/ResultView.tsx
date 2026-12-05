import { useState } from 'react';
import { Plot } from '../components/Plot';
import { DataTable, Disclosure, ErrorNote } from '../components/ui';
import { api, ApiError, ResultBody, ResultsChange, SessionPayload } from './api';
import type { Cell, Row } from '../lib/data';

export const formatResultValue = (v: unknown, identifier = false) => {
  if (v === null || v === undefined) return '–';
  if (identifier) return String(v);
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString('en-US') : v.toLocaleString('en-US', { maximumSignificantDigits: 5 });
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return String(v);
};

/** A table cell in the profile and row views, in the browser's locale. */
export const fmt = (v: unknown) =>
  v === null || v === undefined
    ? '–'
    : typeof v === 'number'
      ? (Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumSignificantDigits: 4 }))
      : String(v);

/** Decimal units, so that a small file never reads as "0.0 MB". */
export const formatBytes = (bytes: number) =>
  bytes < 1000 ? `${bytes} B` : bytes < 1e6 ? `${(bytes / 1000).toFixed(1)} KB` : `${(bytes / 1e6).toFixed(2)} MB`;

/** Shown on a saved result computed before the column roles or date formats last changed. */
export function Outdated({ session, record, scope, onResultsChange }: {
  session: SessionPayload; record: { id?: string; schema_version?: number; data_version?: number }; scope?: { description: string };
  onResultsChange: ResultsChange;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const id = record.id;
  const retyped = (record.schema_version ?? 1) !== (session.schema_version ?? 1);
  const refiltered = (scope?.description ?? '') !== (session.scope?.description ?? '');
  const cleaned = (record.data_version ?? 1) !== (session.data_version ?? 1);
  if (!id || !(retyped || refiltered || cleaned)) return null;
  const recompute = async () => {
    setBusy(true);
    setError('');
    try {
      const updated = await api.recompute(session.session_id, id);
      onResultsChange((current) => current.map((r) => (r.id === id ? updated : r)));
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mb-3 rounded-xl border border-signal/35 bg-signal-soft/75 px-4 py-2.5 text-sm text-ink">
      <p className="flex flex-wrap items-center justify-between gap-2">
        <span>{cleaned ? 'Outdated: computed before the data was cleaned or restored.' : `Computed before the ${retyped ? 'column settings' : 'global filters'} changed.`}</span>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={busy} onClick={recompute}>
          {busy ? 'Recomputing…' : 'Recompute'}
        </button>
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

export function ResultView({ result, compact = false }: { result: ResultBody; compact?: boolean }) {
  const rows = (result.table?.rows ?? []) as Row[];
  const comparison = result.operation === 'compare_entity';
  const records = result.operation === 'lookup_rows' || result.operation === 'rank';
  const columns = (result.table?.columns ?? []).map((c) => ({
    key: c, label: c.replaceAll('_', ' '),
    format: (v: Cell) => formatResultValue(v, records && result.column_roles?.[c] === 'identifier'),
  }));
  const primary = ['metric', 'target', 'reference_n', 'reference_mean', 'reference_median', 'rank', 'percentile'];
  return (
    <div className="space-y-4">
      {result.scope && <p className="text-xs font-semibold text-accent">Filtered: {result.scope.description} · {result.scope.rows.toLocaleString()} of {result.scope.total_rows.toLocaleString()} rows</p>}
      {comparison && <DataTable rows={rows} maxHeight={360} columns={primary.map((key) => ({
        key, label: { metric: 'Metric', target: 'Target', reference_n: 'Valid reference rows', reference_mean: 'Reference mean',
          reference_median: 'Reference median', rank: 'Rank', percentile: 'Percentile' }[key] ?? key, format: (v: Cell) => formatResultValue(v),
      }))} />}
      {result.figure && (
        <Plot
          ariaLabel={`${result.title}. Values are listed in the table below the chart.`}
          height={compact ? 320 : 400}
          data={result.figure.data}
          layout={{ ...result.figure.layout, title: compact ? undefined : result.figure.layout.title }}
        />
      )}
      {result.notes && result.notes.length > 0 && (
        <ul className="list-disc space-y-1 rounded-xl border border-paper-line bg-paper px-4 py-3 pl-8 text-sm text-ink-soft">
          {result.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {result.facts && !result.figure && !comparison && !(compact && result.operation === 'aggregate') && (
        <dl className="grid gap-x-4 gap-y-2 rounded-xl border border-paper-line bg-paper p-4 text-sm sm:grid-cols-[12rem_1fr]">
          {Object.entries(result.facts).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-semibold text-ink">{k.replace(/_/g, ' ')}</dt>
              <dd className="font-mono text-xs tabular-nums text-ink-soft">{formatResultValue(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {result.table && rows.length > 0 && (
        result.figure || comparison ? (
          <Disclosure summary={comparison ? 'Distribution, ties and missing values'
            : result.table_role === 'summary' ? `Summary statistics for this chart (${rows.length} rows)` : `Values plotted in this chart (${rows.length} rows)`}>
            <DataTable rows={rows} maxHeight={320} columns={columns} />
          </Disclosure>
        ) : (
          <DataTable rows={rows} maxHeight={360} columns={columns} />
        )
      )}
      {typeof result.rows_used === 'number' && (
        <p className="font-mono text-[0.72rem] text-ink-faint">
          Computed by the EDAgent server from {result.rows_used.toLocaleString()} of {result.rows_total?.toLocaleString()} rows.
        </p>
      )}
    </div>
  );
}
