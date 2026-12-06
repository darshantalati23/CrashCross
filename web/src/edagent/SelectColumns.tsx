import { useEffect, useMemo, useRef, useState } from 'react';
import { ErrorNote } from '../components/ui';
import type { ProjectionReply, ProjectionRequest } from './projection.worker';

export interface ProjectionLimits { rows: number; cells: number; columns: number }

/** The most data records allowed for a selection: the smaller of the record cap and the cell budget divided by the width. */
export const recordCapacity = (limits: ProjectionLimits, columns: number) =>
  Math.min(limits.rows, Math.floor(limits.cells / Math.max(1, columns)));

const TIMEOUT_MS = 180_000;
const count = (n: number) => n.toLocaleString('en-US');

export function SelectColumns({ file, limits, maxBytes, onUpload, onClose }: {
  file: File;
  limits: ProjectionLimits;
  maxBytes: number;
  onUpload: (file: File) => void;
  onClose: () => void;
}) {
  const [delimiter, setDelimiter] = useState(/\.tsv$/i.test(file.name) ? '\t' : ',');
  const [names, setNames] = useState<string[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [search, setSearch] = useState('');
  const [ready, setReady] = useState<{ file: File; rows: number }>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [progress, setProgress] = useState<{ fraction: number; rows: number }>();
  const [preparing, setPreparing] = useState(false); // reading only the header shows no record counts
  const worker = useRef<Worker>();
  const timer = useRef<number>();
  const stop = () => {
    worker.current?.terminate();
    worker.current = undefined;
    window.clearTimeout(timer.current);
  };
  useEffect(() => stop, []);

  const busy = progress !== undefined;
  const capacity = recordCapacity(limits, selected.length);
  // Matching is on names only and never changes the selection, which is kept by column position.
  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return names.flatMap((name, index) => !needle || name.toLowerCase().includes(needle) ? [index] : []);
  }, [names, search]);

  const run = (separator: string, columns?: number[]) => {
    stop();
    setError('');
    setNotice('');
    setReady(undefined);
    setProgress({ fraction: 0, rows: 0 });
    setPreparing(!!columns);
    const task = new Worker(new URL('./projection.worker.ts', import.meta.url), { type: 'module' });
    worker.current = task;
    const failed = (message: string) => { stop(); setProgress(undefined); setError(message); };
    timer.current = window.setTimeout(() => failed('Preparing this file timed out after 3 minutes. Try fewer columns or a smaller file.'), TIMEOUT_MS);
    task.onerror = () => failed('The browser could not start reading this file.');
    task.onmessage = ({ data }: MessageEvent<ProjectionReply>) => {
      if (task !== worker.current) return;
      if (data.type === 'progress') return setProgress({ fraction: data.fraction, rows: data.rows });
      stop();
      setProgress(undefined);
      if (data.type === 'columns') setNames(data.names);
      if (data.type === 'ready') setReady({ file: data.file, rows: data.rows });
      if (data.type === 'error') setError(data.message);
    };
    task.postMessage({ file, delimiter: separator, columns, maxBytes,
      maxRows: recordCapacity(limits, columns?.length ?? 1) } satisfies ProjectionRequest);
  };

  // Stopping is the person's choice, so it is reported as a status rather than as a failure.
  const cancel = () => {
    stop();
    setProgress(undefined);
    setNotice('Stopped. Nothing was uploaded and your column selection is kept.');
  };

  const toggle = (index: number, on: boolean) => {
    setReady(undefined);
    setSelected((current) => on ? [...current, index] : current.filter((i) => i !== index));
  };

  const download = () => {
    if (!ready) return;
    const url = URL.createObjectURL(ready.file);
    const link = document.createElement('a');
    link.href = url;
    link.download = ready.file.name;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
  };

  return (
    <section aria-label="Select columns" className="plate space-y-4 p-5">
      <h3 className="font-serif text-xl font-semibold">Select columns from {file.name}</h3>
      <p className="text-sm">The browser scans the file and keeps every record. Only your selected columns are uploaded for server analysis.</p>
      <details className="text-sm text-ink-soft">
        <summary className="cursor-pointer font-medium text-ink">What files can be read?</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>UTF-8 text only. Windows-1252 and UTF-16 files are refused rather than guessed; re-save them as CSV UTF-8.</li>
          <li>Records may end in CRLF, LF or CR, even mixed in one file. Quoted fields may contain line breaks.</li>
          <li>Every record needs the header’s number of fields. Extra empty fields are ignored; extra non-empty fields and missing fields are refused with the record number.</li>
          <li>Blank lines are ignored, except in a one-column file, where a blank line is an empty value. Invalid records are never skipped or repaired.</li>
        </ul>
      </details>
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-sm">Delimiter
          <select className="rounded border border-ink/20 p-2" value={delimiter} onChange={(event) => {
            setDelimiter(event.target.value); setNames([]); setSelected([]); setReady(undefined); setError(''); setNotice('');
          }} disabled={busy}>
            <option value=",">Comma</option><option value=";">Semicolon</option><option value={'\t'}>Tab</option><option value="|">Pipe</option>
          </select>
        </label>
        <button className="btn-secondary" type="button" disabled={busy} onClick={() => run(delimiter)}>Read column names</button>
      </div>

      {!!names.length && <div className="space-y-3">
        <label className="grid gap-1 text-sm font-medium">Search {count(names.length)} columns
          <input type="search" className="input font-normal" value={search} disabled={busy} placeholder="For example weather"
            onChange={(event) => setSearch(event.target.value)} />
        </label>
        <p role="status" className="text-sm">
          <strong>{selected.length} of {limits.columns} columns selected.</strong>{' '}
          {selected.length
            ? <>Up to {count(capacity)} data records can be prepared: the smaller of {count(limits.rows)} records and {count(limits.cells)} cells ÷ {selected.length} column{selected.length === 1 ? '' : 's'}. This is a limit, not the size of your file, which is only known after it is scanned.</>
            : <>The record limit depends on how many columns you keep: {count(recordCapacity(limits, 1))} for one, {count(recordCapacity(limits, 6))} for six, {count(recordCapacity(limits, 7))} for seven (limit of {count(limits.cells)} cells in total).</>}
        </p>
        {!!selected.length && <div className="flex flex-wrap items-center gap-2" aria-label="Selected columns">
          {selected.map((index) => (
            <button key={index} type="button" disabled={busy} onClick={() => toggle(index, false)}
              aria-label={`Remove ${names[index] || 'blank heading'} (column ${index + 1}) from the selection`}
              className="rounded-full border border-ink/30 px-2.5 py-0.5 text-xs hover:bg-paper-strong disabled:opacity-50">
              {names[index] || '(Blank heading)'} <span aria-hidden>×</span>
            </button>
          ))}
          <button type="button" className="text-xs underline disabled:opacity-50" disabled={busy}
            onClick={() => { setSelected([]); setReady(undefined); }}>Clear selection</button>
        </div>}
        <fieldset disabled={busy} className="max-h-64 space-y-2 overflow-auto rounded border border-ink/10 p-2">
          <legend className="px-1 text-sm font-medium">Showing {count(shown.length)} of {count(names.length)} columns</legend>
          {!shown.length && <p className="text-sm text-ink-soft">No column name contains “{search.trim()}”.</p>}
          {shown.map((index) => (
            <label key={index} className="flex items-start gap-2 break-all text-sm">
              <input type="checkbox" checked={selected.includes(index)} disabled={!selected.includes(index) && selected.length >= limits.columns}
                onChange={(event) => toggle(index, event.target.checked)} />
              {names[index] || '(Blank heading)'} <span className="text-ink-soft">({index + 1})</span>
            </label>
          ))}
        </fieldset>
      </div>}

      {progress && <div className="space-y-1">
        <progress className="w-full" aria-label="Reading dataset" value={progress.fraction} max={1} />
        <p role="status" className="text-sm">
          {preparing
            ? `${Math.round(progress.fraction * 100)}% of the file scanned · ${count(progress.rows)} records read so far · limit ${count(capacity)} records for ${selected.length} column${selected.length === 1 ? '' : 's'}`
            : 'Reading the column names…'}
        </p>
      </div>}
      {notice && <p role="status" className="text-sm">{notice}</p>}
      {ready && <p role="status" className="text-sm">{count(ready.rows)} records ready. Keep the CSV extract if you want to reproduce this analysis later.</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap gap-2">
        {ready ? <>
          <button className="btn-primary" type="button" onClick={() => onUpload(ready.file)}>Upload selected columns</button>
          <button className="btn-secondary" type="button" onClick={download}>Download CSV extract</button>
        </> : busy
          ? <button className="btn-primary" type="button" onClick={cancel}>Stop</button>
          : <button className="btn-primary" type="button" disabled={!selected.length}
            onClick={() => run(delimiter, [...selected].sort((a, b) => a - b))}>Prepare selected columns</button>}
        <button className="btn-secondary" type="button" onClick={onClose}>Close</button>
      </div>
    </section>
  );
}
