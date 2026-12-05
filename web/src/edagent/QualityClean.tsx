/** Quality & Clean: what is wrong, what could be done about it, what has been changed, and the way back. */
import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Download, Info, Redo2, RotateCcw, Undo2 } from 'lucide-react';
import { api, ApiError, ExportKind, HistoryAction, Recommendation, SessionPayload, Step } from './api';
import { CleaningForm } from './CleaningForm';
import { CleaningPreview, Comparison, Proposal } from './CleaningPreview';
import { save } from './Reports';
import { fmt } from './ResultView';
import { useSessionState } from './sessionState';
import { Badge, DataTable, ErrorNote, Segmented, Spinner } from '../components/ui';
import type { Row } from '../lib/data';

type Section = 'checks' | 'clean' | 'history';

/** The working data against the import, with Undo, Redo, Reset and the cleaned downloads. */
function WorkingData({ s, onUpdate }: { s: SessionPayload; onUpdate: (next: SessionPayload) => void }) {
  const state = s.cleaning;
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const changes = state?.history.length ?? 0;

  const act = async (label: string, work: () => Promise<void>) => {
    setBusy(label);
    setError('');
    try {
      await work();
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy('');
    }
  };
  const move = (action: HistoryAction) => act(action === 'reset' ? 'Restoring the original…' : 'Rebuilding the data…', async () => {
    onUpdate(await api.history(s.session_id, action, s.data_version ?? 1));
    setConfirming(false);
  });
  const download = (kind: ExportKind, suffix: string) => act('Preparing the download…', async () => {
    save(await api.exportFile(s.session_id, kind), `edagent_${s.filename.replace(/\.[^.]+$/, '') || 'dataset'}_${suffix}`);
  });

  if (!state) {
    return <p className="rounded-xl border border-paper-line bg-white px-4 py-3 text-sm text-ink-soft">
      <strong className="text-ink">Working data: as imported.</strong> Changes you confirm here make a separate working copy; the imported
      file is never altered, and every change can be undone.
    </p>;
  }
  const listed = (label: string, names: string[]) => names.length > 0 && <li><strong>{label}:</strong> {names.join(', ')}</li>;
  return (
    <section aria-labelledby="working-data" className="plate space-y-3 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="working-data" className="font-serif text-lg font-semibold text-ink">
          Working data · {changes === 0 ? 'back to the original' : `${changes} change${changes === 1 ? '' : 's'} applied`}
        </h3>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-secondary py-1.5" disabled={!!busy || !changes} onClick={() => move('undo')}
            title={changes ? `Undo: ${state.history[changes - 1].titles.join('; ')}` : undefined}><Undo2 aria-hidden className="h-4 w-4" /> Undo</button>
          <button type="button" className="btn-secondary py-1.5" disabled={!!busy || !state.redo.length} onClick={() => move('redo')}
            title={state.redo.length ? `Redo: ${state.redo.join('; ')}` : undefined}><Redo2 aria-hidden className="h-4 w-4" /> Redo</button>
          <button type="button" className="btn-secondary py-1.5" disabled={!!busy} aria-expanded={confirming} onClick={() => setConfirming(!confirming)}>
            <RotateCcw aria-hidden className="h-4 w-4" /> Reset to original</button>
        </div>
      </div>
      {confirming && <div role="alertdialog" aria-label="Confirm reset" className="flex flex-wrap items-center gap-3 rounded-lg border border-signal/40 bg-signal-soft/75 px-3.5 py-2.5 text-sm">
        <p className="min-w-0 flex-1 basis-60 text-ink">Discard every change, including anything Redo could restore?</p>
        <button type="button" className="btn-primary py-1.5" disabled={!!busy} onClick={() => move('reset')}>Reset to original</button>
        <button type="button" className="btn-secondary py-1.5" onClick={() => setConfirming(false)}>Keep changes</button>
      </div>}
      <Comparison before={state.original} after={state.current} labels={['Imported', 'Working']} />
      <ul className="space-y-0.5 text-xs text-ink-soft">
        {listed('Added columns', state.columns_added)}
        {listed('Removed columns', state.columns_removed)}
        {listed('Renamed', Object.entries(state.columns_renamed).map(([a, b]) => `${a} → ${b}`))}
        {listed('Changed values in', state.columns_changed)}
      </ul>
      {changes > 0 && <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="btn-primary py-1.5" disabled={!!busy} onClick={() => download('cleaned.csv', 'cleaned.csv')}>
          <Download aria-hidden className="h-4 w-4" /> Download cleaned CSV</button>
        <button type="button" className="btn-secondary py-1.5" disabled={!!busy} onClick={() => download('history.json', 'history.json')}>
          <Download aria-hidden className="h-4 w-4" /> Download steps (JSON)</button>
        <p className="basis-full text-xs text-ink-faint">The CSV holds every working row, whatever the global filters show. Text that starts like a spreadsheet
          formula gets a leading apostrophe; a spreadsheet may still drop leading zeros when it opens a CSV.</p>
      </div>}
      {busy && <Spinner label={busy} />}
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}

function Suggestions({ s, onPreview, onDecide }: { s: SessionPayload; onPreview: (steps: Step[]) => void; onDecide: (step: Step) => void }) {
  const [found, setFound] = useState<Recommendation[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setFound(null);
    setError('');
    api.recommendations(s.session_id)
      .then((r) => { if (active) setFound(r.recommendations); })
      .catch((e: ApiError) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [s.session_id, s.data_version, s.schema_version]);

  return (
    <section aria-labelledby="suggested" className="space-y-2.5">
      <h3 id="suggested" className="font-serif text-xl font-semibold text-ink">Suggested fixes</h3>
      <p className="text-xs text-ink-soft">Found by fixed rules, without AI. Nothing is applied until you preview and confirm it.</p>
      {error && <ErrorNote>{error}</ErrorNote>}
      {!found && !error && <Spinner label="Looking for problems…" />}
      {found?.length === 0 && <p className="card p-4 text-sm text-ink-soft">No fix is suggested for this data.</p>}
      <ul className="space-y-2.5">
        {found?.map((r) => (
          <li key={r.id} className="card flex flex-wrap items-start justify-between gap-3 p-3.5 text-sm">
            <div className="min-w-0 flex-1 basis-64 space-y-0.5">
              <p className="font-semibold text-ink">{r.title}</p>
              <p className="break-words text-ink-soft">{r.issue}</p>
              <p className="text-ink"><strong>Possible fix:</strong> {r.treatment}</p>
              <p className="text-xs text-ink-faint">{r.consequence}</p>
            </div>
            <button type="button" className="btn-secondary py-1.5"
              onClick={() => (r.needs_decision ? onDecide(r.steps[0]) : onPreview(r.steps))}>
              {r.needs_decision ? 'Review settings' : 'Preview fix'}<span className="sr-only">: {r.title}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Checks({ s }: { s: SessionPayload }) {
  const warnings = s.overview.warnings;
  const serious = warnings.filter((x) => x.severity === 'warning').length;
  const missing = s.overview.column_info.filter((c) => c.missing > 0).sort((a, b) => b.missing - a.missing);
  return (
    <section aria-labelledby="checks" className="space-y-3">
      <h3 id="checks" className="font-serif text-xl font-semibold text-ink">Quality checks</h3>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={serious > 0 ? 'warn' : 'ok'}>{serious} warning{serious === 1 ? '' : 's'}</Badge>
        <Badge tone="neutral">{warnings.length - serious} informational note{warnings.length - serious === 1 ? '' : 's'}</Badge>
        <Badge tone="neutral">{missing.length} column{missing.length === 1 ? '' : 's'} with missing values</Badge>
      </div>
      {warnings.length === 0 ? <p className="card p-4 text-sm text-ink-soft">No issues were flagged by the automatic checks.</p> : (
        <ul className="space-y-2">
          {warnings.map((x, i) => (
            <li key={i} className={`flex items-start gap-3 rounded-xl border border-l-4 px-4 py-3 text-sm ${
              x.severity === 'warning' ? 'border-signal/35 border-l-signal bg-signal-soft/75 text-ink' : 'border-paper-line border-l-accent bg-white text-ink-soft'}`}>
              {x.severity === 'warning' ? <AlertTriangle aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-signal" /> : <Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent" />}
              <span><strong className="text-ink">{x.column ?? 'Dataset'}</strong> — {x.message}</span>
            </li>
          ))}
        </ul>
      )}
      {missing.length > 0 && <DataTable caption="Missing values by column" rows={missing as unknown as Row[]} maxHeight={320} columns={[
        { key: 'name', label: 'Column', format: (v) => <span className="font-semibold text-ink">{String(v)}</span> },
        { key: 'missing', label: 'Missing', align: 'right', format: (v) => fmt(v) },
        { key: 'missing_percent', label: 'Missing %', align: 'right', format: (v) => `${Number(v).toFixed(2)}%` },
      ]} />}
      <p className="text-xs text-ink-faint">Checks: duplicates, missingness (&gt; 20% / &gt; 50%), constant columns, likely identifiers, mixed
        numeric/text values, high cardinality and IQR outliers. Flags are prompts for review.</p>
    </section>
  );
}

export function QualityCleanTab({ s, onUpdate }: { s: SessionPayload; onUpdate: (next: SessionPayload) => void }) {
  const [section, setSection] = useSessionState<Section>(s.session_id, 'clean.section', 'checks');
  const [proposal, setProposal] = useState<{ id: number; value: Proposal } | null>(null);
  const [seed, setSeed] = useState<{ id: number; step?: Step }>({ id: 0 });
  const [applied, setApplied] = useState('');
  const panel = useRef<HTMLDivElement>(null);
  const history = s.cleaning?.history ?? [];

  const preview = (steps: Step[]) => {
    setApplied('');
    setProposal((p) => ({ id: (p?.id ?? 0) + 1, value: { steps } }));
    setTimeout(() => panel.current?.scrollIntoView({ block: 'nearest' }), 0);
  };
  const decide = (step: Step) => { setSeed((now) => ({ id: now.id + 1, step })); setSection('clean'); };

  return (
    <div className="space-y-5">
      <WorkingData s={s} onUpdate={(next) => { setProposal(null); setApplied(''); onUpdate(next); }} />
      <Segmented<Section> label="Quality and cleaning" value={section} onChange={setSection} options={[
        { value: 'checks', label: 'Problems and fixes' }, { value: 'clean', label: 'Clean by hand' }, { value: 'history', label: `History (${history.length})` },
      ]} />

      <div ref={panel} className="scroll-mt-20 space-y-2">
        {applied && <p role="status" className="rounded-xl border border-ok/30 bg-ok-soft px-4 py-2.5 text-sm font-semibold text-ok">{applied}</p>}
        {proposal && <CleaningPreview key={proposal.id} session={s} proposal={proposal.value} onUpdate={onUpdate}
          onDone={(outcome) => { setProposal(null); setApplied(outcome === 'applied' ? 'Change applied to the working data. Undo is above.' : ''); }} />}
      </div>

      {section === 'checks' && <>
        <Suggestions s={s} onPreview={preview} onDecide={decide} />
        <Checks s={s} />
      </>}
      {section === 'clean' && <section aria-label="Clean by hand" className="plate space-y-3 p-4 sm:p-5">
        <p className="text-sm text-ink-soft">Choose an operation and preview it. You can also ask in Chat, for example “remove duplicate rows”.</p>
        {/* Remounted when a suggestion seeds it or the columns change, so it never holds a column that is gone. */}
        <CleaningForm key={`${seed.id}:${s.data_version}`} session={s} seed={seed.step} onPreview={(step) => preview([step])} />
      </section>}
      {section === 'history' && <section aria-label="Cleaning history" className="space-y-2.5">
        {history.length === 0 ? <p className="card p-4 text-sm text-ink-soft">No change has been applied.</p> : (
          <ol className="space-y-2">
            {history.map((item, i) => (
              <li key={item.id} className="card p-3.5 text-sm">
                <p className="text-xs text-ink-faint">{i + 1} · {new Date(item.at).toLocaleTimeString()} · {item.rows_removed.toLocaleString()} rows removed, {item.values_changed.toLocaleString()} values changed</p>
                <ul className="mt-0.5 list-disc pl-5 text-ink">{item.titles.map((t, j) => <li key={j} className="break-words">{t}</li>)}</ul>
              </li>
            ))}
          </ol>
        )}
        <p className="text-xs text-ink-faint">Up to {s.cleaning?.limit ?? 25} changes can be kept. Undo rebuilds the data from the imported file.</p>
      </section>}
    </div>
  );
}
