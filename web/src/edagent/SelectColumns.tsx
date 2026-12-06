import { useEffect, useRef, useState } from 'react';
import { ErrorNote } from '../components/ui';
import type { ProjectionReply, ProjectionRequest } from './projection.worker';

export interface ProjectionLimits { rows: number; cells: number; columns: number }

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
  const [ready, setReady] = useState<{ file: File; rows: number }>();
  const [error, setError] = useState('');
  const [progress, setProgress] = useState<number>();
  const worker = useRef<Worker>();
  const timer = useRef<number>();
  const stop = () => {
    worker.current?.terminate();
    worker.current = undefined;
    window.clearTimeout(timer.current);
  };
  useEffect(() => stop, []);

  const run = (separator: string, columns?: number[]) => {
    stop();
    setError('');
    setReady(undefined);
    setProgress(0);
    const task = new Worker(new URL('./projection.worker.ts', import.meta.url), { type: 'module' });
    worker.current = task;
    const failed = (message: string) => { stop(); setProgress(undefined); setError(message); };
    timer.current = window.setTimeout(() => failed('Reading this file timed out. Try a smaller CSV or TSV.'), 180_000);
    task.onerror = () => failed('The browser could not read this file.');
    task.onmessage = ({ data }: MessageEvent<ProjectionReply>) => {
      if (task !== worker.current) return;
      if (data.type === 'progress') return setProgress(data.fraction);
      stop();
      setProgress(undefined);
      if (data.type === 'columns') setNames(data.names);
      if (data.type === 'ready') setReady({ file: data.file, rows: data.rows });
      if (data.type === 'error') setError(data.message);
    };
    task.postMessage({ file, delimiter: separator, columns, maxBytes,
      maxRows: Math.min(limits.rows, Math.floor(limits.cells / (columns?.length || 1))) } satisfies ProjectionRequest);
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
      <p className="text-sm">The browser scans the UTF-8 file and keeps every record. Only your selected columns are uploaded for server analysis.</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-sm">Delimiter
          <select className="rounded border border-ink/20 p-2" value={delimiter} onChange={(event) => {
            setDelimiter(event.target.value); setNames([]); setSelected([]); setReady(undefined);
          }} disabled={progress !== undefined}>
            <option value=",">Comma</option><option value=";">Semicolon</option><option value={'\t'}>Tab</option><option value="|">Pipe</option>
          </select>
        </label>
        <button className="btn-secondary" type="button" disabled={progress !== undefined} onClick={() => run(delimiter)}>Read column names</button>
      </div>
      {!!names.length && <fieldset disabled={progress !== undefined} className="max-h-64 space-y-2 overflow-auto">
        <legend className="text-sm font-medium">{selected.length} of {limits.columns} allowed columns selected</legend>
        {names.map((name, index) => (
          <label key={index} className="flex items-start gap-2 break-all text-sm">
            <input type="checkbox" checked={selected.includes(index)} disabled={!selected.includes(index) && selected.length >= limits.columns}
              onChange={(event) => { setReady(undefined); setSelected(event.target.checked ? [...selected, index] : selected.filter((i) => i !== index)); }} />
            {name || '(Blank heading)'} <span className="text-ink-soft">({index + 1})</span>
          </label>
        ))}
      </fieldset>}
      {progress !== undefined && <progress className="w-full" aria-label="Reading dataset" value={progress} max={1} />}
      {ready && <p role="status" className="text-sm">{ready.rows.toLocaleString()} records ready. Keep the CSV extract if you want to reproduce this analysis later.</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap gap-2">
        {ready ? <>
          <button className="btn-primary" type="button" onClick={() => onUpload(ready.file)}>Upload selected columns</button>
          <button className="btn-secondary" type="button" onClick={download}>Download CSV extract</button>
        </> : <button className="btn-primary" type="button" disabled={!selected.length || progress !== undefined}
          onClick={() => run(delimiter, [...selected].sort((a, b) => a - b))}>Prepare selected columns</button>}
        <button className="btn-secondary" type="button" onClick={onClose}>Cancel</button>
      </div>
    </section>
  );
}
