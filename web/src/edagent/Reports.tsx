/** Two different documents: an automatic analysis of the data, and an export of what was done in the session. */
import { useEffect, useRef, useState } from 'react';
import { Download, Printer, Trash2 } from 'lucide-react';
import { api, ApiError, ExportKind, ReportDepth, SessionPayload } from './api';
import { useSessionState } from './sessionState';
import { KeepCopy } from './Workspaces';
import { ErrorNote, Segmented, Spinner } from '../components/ui';

const baseName = (filename: string) => filename.replace(/\.[^.]+$/, '') || 'dataset';

export function save(content: Blob, name: string) {
  const url = URL.createObjectURL(content);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

interface Generated { html: Blob; depth: ReportDepth; basis: string }

/** The report in a frame that may print but never run scripts. */
function Preview({ report, filename }: { report: Generated; filename: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [url, setUrl] = useState('');
  useEffect(() => {
    // A blob URL, unlike srcdoc, keeps the report's contents links inside the frame.
    const next = URL.createObjectURL(report.html);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [report.html]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2.5">
        <button type="button" className="btn-primary" onClick={() => save(report.html, `edagent_${baseName(filename)}_eda_${report.depth}.html`)}>
          <Download aria-hidden className="h-4 w-4" /> Download HTML
        </button>
        <button type="button" className="btn-secondary" onClick={() => frame.current?.contentWindow?.print()}>
          <Printer aria-hidden className="h-4 w-4" /> Print or save as PDF
        </button>
      </div>
      {url && <iframe ref={frame} src={url} title="EDA report preview" sandbox="allow-same-origin allow-modals"
        className="h-[34rem] w-full rounded-lg border border-paper-line bg-white" />}
    </div>
  );
}

function EdaReport({ s }: { s: SessionPayload }) {
  const [depth, setDepth] = useSessionState<ReportDepth>(s.session_id, 'report.depth', 'quick');
  const [objective, setObjective] = useSessionState(s.session_id, 'report.objective', '');
  const [report, setReport] = useSessionState<Generated | null>(s.session_id, 'report.document', null);
  const [busy, setBusy] = useSessionState(s.session_id, 'report.busy', false);
  const [error, setError] = useSessionState(s.session_id, 'report.error', '');
  const basis = `${s.schema_version}:${s.data_version}:${s.scope?.description ?? ''}`;

  const generate = async () => {
    setBusy(true);
    setError('');
    try {
      const html = await api.report(s.session_id, depth, objective.trim() || undefined);
      setReport({ html, depth, basis });
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="eda-report" className="plate space-y-4 p-5">
      <div className="border-b border-paper-line pb-3">
        <h3 id="eda-report" className="font-serif text-xl font-semibold text-ink">Generate EDA report</h3>
        <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
          Analyses {s.scope ? 'the filtered rows' : 'the whole file'}{s.cleaning?.history.length ? ' of the cleaned data, and lists the changes made' : ''}. Choose Quick for data quality, typical values and standout patterns.
          Choose Detailed to investigate missingness patterns, group differences, associations and time trends when the data support them.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <p className="mb-1 text-xs font-semibold text-ink-soft">Depth</p>
          <Segmented<ReportDepth> label="Report depth" value={depth} onChange={setDepth}
            options={[{ value: 'quick', label: 'Quick' }, { value: 'detailed', label: 'Detailed' }]} />
        </div>
        <label className="min-w-0 flex-1 basis-64 text-xs font-semibold text-ink-soft">
          Objective (optional)
          <input className="input mt-1 w-full font-normal" maxLength={300} value={objective}
            placeholder="e.g. what is associated with Total Score?" onChange={(e) => setObjective(e.target.value)} />
          <span className="mt-1 block font-normal">Name a column. Detailed adds an association analysis for the named measure or category.</span>
        </label>
        <button type="button" className="btn-primary" disabled={busy} onClick={generate}>
          {busy ? 'Analysing…' : report ? 'Generate again' : 'Generate report'}
        </button>
      </div>
      {busy && <Spinner label="Analysing the data. Large files can take a few seconds." />}
      {error && <ErrorNote>{error}</ErrorNote>}
      {report && !busy && (
        <>
          {report.basis !== basis && (
            <p role="status" className="text-sm font-medium text-signal-dark">
              The data, filters or column settings changed after this report was made. Generate it again to include them.
            </p>
          )}
          <Preview report={report} filename={s.filename} />
        </>
      )}
    </section>
  );
}

const CLEANED: [ExportKind, string, string][] = [
  ['cleaned.csv', 'CSV', 'The cleaned working data, every row. Cells a spreadsheet would read as formulas start with an apostrophe.'],
  ['history.json', 'steps', 'The cleaning steps with their parameters and the checksum of the file they apply to.'],
];
const EXPORTS: [ExportKind, string, string][] = [
  ['report.html', 'HTML', 'Every chart and chat answer, with its table. Charts become interactive when online.'],
  ['bundle.zip', 'ZIP', 'The HTML export, results JSON, the column profile and every result table as CSV.'],
  ['results.json', 'JSON', 'Overview, global filters, chart specifications, tables and chat answers.'],
];
const REPRODUCIBLE: [ExportKind, string, string][] = [
  ['analysis.zip', 'workflow ZIP', 'Python script, Jupyter notebook, manifest, dependencies and instructions.'],
  ['analysis.py', 'Python script', 'Recompute the tables and chart data from the recorded input.'],
  ['analysis.ipynb', 'Jupyter notebook', 'Run and inspect the workflow one cell at a time.'],
  ['workflow.json', 'manifest', 'Inspect dataset checksums, versions, confirmed steps and calculation parameters.'],
];

function SessionExport({ s }: { s: SessionPayload }) {
  const [busy, setBusy] = useState<ExportKind | null>(null);
  const [error, setError] = useState('');
  const download = async (kind: ExportKind) => {
    setBusy(kind);
    setError('');
    try {
      save(await api.exportFile(s.session_id, kind), `edagent_${baseName(s.filename)}_${kind}`);
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(null);
    }
  };
  const charts = s.results.filter((r) => r.kind === 'chart').length;
  const chats = s.results.filter((r) => r.kind === 'chat').length;
  const downloads = (items: [ExportKind, string, string][]) => (
    <ul className="space-y-2.5">
      {items.map(([kind, label, description]) => (
        <li key={kind} className="flex flex-wrap items-center justify-between gap-3">
          <p className="min-w-0 flex-1 basis-60 text-sm text-ink-soft">{description}</p>
          <button type="button" className="btn-secondary w-48 justify-center" disabled={!!busy} onClick={() => download(kind)}>
            <Download aria-hidden className="h-4 w-4" /> {busy === kind ? 'Preparing…' : `Download ${label}`}
          </button>
        </li>
      ))}
    </ul>
  );
  return (
    <section aria-labelledby="session-export" className="plate space-y-3 p-5">
      <div className="border-b border-paper-line pb-3">
        <h3 id="session-export" className="font-serif text-xl font-semibold text-ink">Export session</h3>
        <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
          A record of what you did here: the overview and quality checks, <strong className="text-ink">{charts} chart(s)</strong> and{' '}
          <strong className="text-ink">{chats} chat answer(s)</strong>. AI-written text is labelled separately from computed values.
        </p>
      </div>
      {downloads([...(s.cleaning?.history.length ? CLEANED : []), ...EXPORTS])}
      <div className="space-y-3 border-t border-paper-line pt-3">
        <h4 className="font-serif text-lg font-semibold text-ink">Export reproducible analysis</h4>
        <p className="text-sm text-ink-soft">
          Use {s.details.projected ? 'the selected-column CSV extract' : 'the same input file'} to rerun confirmed cleaning and recent
          charts and Chat calculations. The workflow excludes source data and can contain private filter or cleaning values.
        </p>
        {downloads(REPRODUCIBLE)}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}

export function ReportsTab({ s, onDelete }: { s: SessionPayload; onDelete: () => void }) {
  return (
    <div className="space-y-5">
      <EdaReport s={s} />
      <SessionExport s={s} />
      <KeepCopy s={s} />
      <div className="rounded-xl border border-signal/35 bg-signal-soft/75 p-4">
        <button type="button" className="btn-secondary text-signal-dark" onClick={onDelete}>
          <Trash2 aria-hidden className="h-4 w-4" /> Delete session now
        </button>
        <p className="mt-1.5 text-xs text-ink-soft">Removes the uploaded data and all results from the server immediately.</p>
      </div>
    </div>
  );
}
