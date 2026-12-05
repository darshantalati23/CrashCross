/**
 * One preview-and-confirm panel for every way of changing the data: manual cleaning, suggested
 * fixes and Chat. The server computes the preview; nothing changes until Apply sends it back.
 */
import { useEffect, useRef, useState } from 'react';
import { api, ApiError, DataSummary, FilterChoice, Preview, PreviewStep, RowSample, SessionPayload, Step } from './api';
import { formatResultValue } from './ResultView';
import { DataTable, ErrorNote, Spinner } from '../components/ui';
import type { Cell, Row } from '../lib/data';

const MEASURES: [keyof DataSummary, string][] = [
  ['rows', 'Rows'], ['columns', 'Columns'], ['missing_cells', 'Missing cells'], ['duplicate_rows', 'Duplicate rows'],
];

/** Two summaries side by side, with the difference stated in words rather than colour alone. */
export function Comparison({ before, after, labels = ['Now', 'After'] }: { before: DataSummary; after: DataSummary; labels?: [string, string] }) {
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {MEASURES.map(([key, name]) => {
        const change = after[key] - before[key];
        return (
          <div key={key} className="rounded-lg border border-paper-line bg-paper px-3 py-2">
            <dt className="font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-ink-faint">{name}</dt>
            <dd className="mt-0.5 text-sm text-ink">
              <span className="sr-only">{labels[0]} </span>{before[key].toLocaleString()}
              <span aria-hidden> → </span><span className="sr-only">, {labels[1].toLowerCase()} </span>
              <strong>{after[key].toLocaleString()}</strong>
              {change !== 0 && <span className="ml-1 text-xs text-ink-soft">({change > 0 ? '+' : '−'}{Math.abs(change).toLocaleString()})</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function Sample({ title, sample }: { title: string; sample: RowSample }) {
  return (
    <div className="min-w-0 flex-1 basis-72">
      <p className="mb-1 text-xs font-semibold text-ink-soft">{title}</p>
      <DataTable caption={title} rows={sample.rows as Row[]} maxHeight={240} columns={sample.columns.map((c) => ({
        key: c, label: c, format: (v: Cell) => formatResultValue(v, c === 'record'),
      }))} />
    </div>
  );
}

function StepPreview({ step, number }: { step: PreviewStep; number: number | null }) {
  return (
    <li className="space-y-2">
      <p className="font-semibold text-ink">{number !== null && `${number}. `}{step.title}</p>
      {step.notes.length > 0 && <ul className="list-disc pl-5 text-xs text-ink-soft">{step.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      {step.labels && <div>
        <p className="mb-1 text-xs font-semibold text-ink-soft">Label counts in {step.labels.column}</p>
        <DataTable caption={`Label counts in ${step.labels.column} before and after`} rows={step.labels.counts as unknown as Row[]} maxHeight={220}
          columns={[{ key: 'label', label: 'Label', format: (v) => <span className="whitespace-pre">“{String(v)}”</span> },
            { key: 'before', label: 'Before', align: 'right' }, { key: 'after', label: 'After', align: 'right' }]} />
      </div>}
      {step.removed && <Sample title={`Rows removed (${Math.min(step.removed.rows.length, step.removed.total)} of ${step.removed.total.toLocaleString()} shown)`} sample={step.removed} />}
      {step.changed && !step.labels && <div className="flex flex-wrap gap-3">
        <Sample title={`Before (${step.changed.before.rows.length} of ${step.changed.total.toLocaleString()} affected rows)`} sample={step.changed.before} />
        <Sample title="After" sample={step.changed.after} />
      </div>}
    </li>
  );
}

export interface Proposal {
  steps?: Step[];           // to be previewed on arrival
  preview?: Preview;        // or already previewed, as Chat's proposals are
  choices?: FilterChoice[]; // or waiting for a label to be chosen
  message?: string;
}

export function CleaningPreview({ session, proposal, onUpdate, onDone }: {
  session: SessionPayload; proposal: Proposal; onUpdate: (next: SessionPayload) => void; onDone: (outcome: 'applied' | 'cancelled') => void;
}) {
  const [steps, setSteps] = useState(proposal.steps);
  const [preview, setPreview] = useState(proposal.preview ?? null);
  const [choices, setChoices] = useState(proposal.choices ?? []);
  const [message, setMessage] = useState(proposal.message ?? '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [agreed, setAgreed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const sid = session.session_id;
  const stale = preview !== null && preview.data_version !== (session.data_version ?? 1);

  const compute = async (next: Step[]) => {
    setSteps(next);
    setBusy('Computing the preview…');
    setError('');
    setChoices([]);
    setPreview(null);
    setAgreed(false);
    try {
      setPreview(await api.previewSteps(sid, next));
      setMessage('');
    } catch (e) {
      const err = e as ApiError;
      if (err.code === 'needs_choice') {
        setChoices(err.choices);
        setMessage(err.message);
      } else setError(err.message);
    } finally {
      setBusy('');
    }
  };
  // A panel given only steps computes their preview once, when it appears.
  useEffect(() => {
    if (!proposal.preview && !proposal.choices && proposal.steps) void compute(proposal.steps);
  }, []);
  useEffect(() => { if (preview && !proposal.preview) heading.current?.focus(); }, [preview]);

  const apply = async () => {
    setBusy('Applying the change…');
    setError('');
    try {
      onUpdate(await api.applyPreview(sid, preview!.preview_id, agreed));
      onDone('applied');
    } catch (e) {
      setError((e as ApiError).message);
      setBusy('');
    }
  };

  const risky = (preview?.risks.length ?? 0) > 0;
  return (
    <section aria-label="Proposed change" className="space-y-3 rounded-xl border-2 border-accent bg-white p-3.5 text-sm sm:p-4">
      <h3 ref={heading} tabIndex={-1} className="font-serif text-lg font-semibold text-ink">Proposed change · nothing is changed yet</h3>
      {session.scope && <p className="text-xs text-ink-soft">Cleaning applies to the whole working data; the global filters only limit what you view.</p>}
      {message && <p className="text-ink">{message}</p>}
      {choices.length > 0 && <div className="flex flex-wrap gap-2">
        {choices.map((c) => <button key={c.label} type="button" className="btn-secondary py-1 text-xs" disabled={!!busy}
          onClick={() => compute(c.steps!)}>{c.label}</button>)}
      </div>}
      {preview && <>
        <ol className="space-y-4">
          {preview.steps.map((step, i) => <StepPreview key={i} step={step} number={preview.steps.length > 1 ? i + 1 : null} />)}
        </ol>
        <Comparison before={preview.before} after={preview.after} />
        {risky && <div className="rounded-lg border border-signal/40 bg-signal-soft/75 px-3.5 py-2.5">
          <p className="font-semibold text-signal-dark">Check before applying</p>
          <ul className="list-disc pl-5 text-ink">{preview.risks.map((r) => <li key={r}>{r}</li>)}</ul>
          <label className="mt-2 flex items-start gap-2 font-semibold text-ink">
            <input type="checkbox" className="mt-1" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
            I have read these warnings and want this change
          </label>
        </div>}
      </>}
      {busy && <Spinner label={busy} />}
      {error && <ErrorNote>{error}</ErrorNote>}
      {stale && <p role="status" className="font-semibold text-signal-dark">The data changed after this preview was made.</p>}
      <div className="flex flex-wrap gap-2">
        {preview && !stale && <button type="button" className="btn-primary" disabled={!!busy || (risky && !agreed)} onClick={apply}>Apply change</button>}
        {steps && (stale || (!preview && error)) && <button type="button" className="btn-secondary" disabled={!!busy} onClick={() => compute(steps)}>Preview again</button>}
        <button type="button" className="btn-secondary" disabled={busy === 'Applying the change…'} onClick={() => onDone('cancelled')}>Cancel</button>
      </div>
    </section>
  );
}
