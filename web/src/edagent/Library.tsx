/**
 * The public dataset library: a few small, well-known datasets the server can load directly.
 * The list is metadata only; data is read or fetched when a dataset is chosen.
 */
import { useEffect, useState } from 'react';
import { api, ApiError, DatasetSource, LibraryDataset, SessionPayload } from './api';
import { formatBytes } from './ResultView';
import { useStillWanted } from './sessionState';
import { ErrorNote, Spinner } from '../components/ui';

const external = { target: '_blank', rel: 'noopener noreferrer' } as const;

/** Licence, source and citation, shown wherever a public dataset is described. */
export function Attribution({ source }: { source: DatasetSource }) {
  return (
    <p className="text-xs leading-relaxed text-ink-soft">
      Licence <a className="link" href={source.licence_url} {...external}>{source.licence}</a>
      {source.page && <> · <a className="link" href={source.page} {...external}>Source page</a></>}
      <span className="block">{source.citation}</span>
    </p>
  );
}

export function ColumnNotes({ notes }: { notes?: Record<string, string> }) {
  if (!notes) return null;
  return (
    <dl className="grid gap-x-3 gap-y-1 text-xs sm:grid-cols-[9rem_1fr]">
      {Object.entries(notes).map(([column, note]) => (
        <div key={column} className="contents"><dt className="break-words font-mono font-semibold text-ink">{column}</dt><dd className="text-ink-soft">{note}</dd></div>
      ))}
    </dl>
  );
}

function Preview({ dataset }: { dataset: LibraryDataset }) {
  const { columns, rows } = dataset.preview;
  return (
    <div id={`preview-${dataset.id}`} className="mt-3 space-y-3 border-t border-paper-line pt-3">
      <p className="text-xs text-ink-soft">{dataset.variant}. First {rows.length} rows:</p>
      <div className="overflow-x-auto rounded-lg border border-paper-line" tabIndex={0} role="region" aria-label={`Sample rows of ${dataset.title}`}>
        <table className="w-full text-xs">
          <thead className="bg-paper-well"><tr>{columns.map((c) => <th key={c} scope="col" className="whitespace-nowrap px-2.5 py-1.5 text-left font-semibold">{c}</th>)}</tr></thead>
          <tbody>{rows.map((row, i) => <tr key={i} className="border-t border-paper-line">{row.map((v, j) => <td key={j} className="whitespace-nowrap px-2.5 py-1">{v || '–'}</td>)}</tr>)}</tbody>
        </table>
      </div>
      <ColumnNotes notes={dataset.column_notes} />
      <div>
        <p className="text-xs font-semibold text-ink">Questions to try in Chat</p>
        <ul className="list-disc pl-5 text-xs text-ink-soft">{dataset.questions.map((q) => <li key={q}>{q}</li>)}</ul>
      </div>
      <Attribution source={dataset} />
    </div>
  );
}

export function PublicLibrary({ onLoaded }: { onLoaded: (s: SessionPayload) => void }) {
  const [datasets, setDatasets] = useState<LibraryDataset[] | null>(null);
  const [listError, setListError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [previewed, setPreviewed] = useState('');
  const [opening, setOpening] = useState('');
  const [failure, setFailure] = useState<{ id: string; message: string } | null>(null);
  const wanted = useStillWanted();

  useEffect(() => {
    let active = true;
    setListError('');
    api.library()
      .then((r) => { if (active) setDatasets(r.datasets); })
      .catch((e: ApiError) => { if (active) setListError(e.message); });
    return () => { active = false; };
  }, [attempt]);

  const open = async (dataset: LibraryDataset) => {
    setOpening(dataset.id);
    setFailure(null);
    try {
      const opened = await api.openDataset(dataset.id);
      if (wanted(opened)) onLoaded(opened);
    } catch (e) {
      setFailure({ id: dataset.id, message: (e as ApiError).message });
      setOpening('');
    }
  };

  if (listError) return <div className="space-y-2"><ErrorNote>{listError}</ErrorNote><button type="button" className="btn-secondary" onClick={() => setAttempt((n) => n + 1)}>Try again</button></div>;
  if (!datasets) return <Spinner label="Listing the library…" />;
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-soft">Small, well-known datasets, loaded by the EDAgent server. Nothing to download or install; they work like an upload.</p>
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {datasets.map((d) => {
          const shown = previewed === d.id;
          return (
            <li key={d.id} className={`card flex min-w-0 flex-col p-4 ${shown ? 'sm:col-span-2 lg:col-span-3' : ''}`}>
              <p className="font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-accent">{d.category}</p>
              <h3 className="mt-0.5 font-serif text-lg font-semibold text-ink">{d.title}</h3>
              <p className="mt-1 text-sm leading-relaxed text-ink-soft">{d.description}</p>
              <p className="mt-2 font-mono text-[0.72rem] text-ink-faint">
                {d.rows.toLocaleString()} rows × {d.columns} columns · {formatBytes(d.bytes)} · {d.delivery === 'bundled' ? 'kept on the server' : 'fetched from its source'}
              </p>
              <p className="text-xs text-ink-soft">
                <a className="link" href={d.licence_url} {...external}>{d.licence}</a>
                {d.page && <> · <a className="link" href={d.page} {...external}>Source<span className="sr-only"> of {d.title}</span></a></>}
              </p>
              <div className="mt-auto flex flex-wrap gap-2 pt-3">
                <button type="button" className="btn-primary px-4 py-1.5" disabled={!!opening} onClick={() => open(d)}>
                  {opening === d.id ? 'Loading…' : 'Analyse'}<span className="sr-only"> {d.title}</span>
                </button>
                <button type="button" className="btn-secondary px-4 py-1.5" aria-expanded={shown} aria-controls={`preview-${d.id}`}
                  onClick={() => setPreviewed(shown ? '' : d.id)}>{shown ? 'Hide preview' : 'Preview'}<span className="sr-only"> of {d.title}</span></button>
              </div>
              {opening === d.id && <Spinner label={d.delivery === 'downloaded' ? 'Retrieving it from the source and preparing it…' : 'Preparing it…'} />}
              {failure?.id === d.id && <div className="mt-2"><ErrorNote>{failure.message}</ErrorNote></div>}
              {shown && <Preview dataset={d} />}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
