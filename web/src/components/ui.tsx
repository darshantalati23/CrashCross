import { createContext, ReactNode, useContext, useId, useState } from 'react';
import { ChevronDown, Info, AlertTriangle, Lightbulb } from 'lucide-react';
import { Cell, Row, toCsv } from '../lib/data';

/** Accessible name for tables rendered inside a figure/table frame (set by FigureFrame). */
export const TableNameContext = createContext<string | undefined>(undefined);

export function Disclosure({
  summary,
  children,
  defaultOpen = false,
  className = '',
}: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={`overflow-hidden rounded-xl border border-ink/15 bg-paper-card shadow-card ${className}`}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left text-sm font-semibold text-ink transition-colors hover:bg-paper-well/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-signal"
      >
        <span>{summary}</span>
        <span className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border transition-colors ${open ? 'border-ink bg-ink text-white' : 'border-ink/20 bg-paper text-ink-soft'}`}>
          <ChevronDown
            aria-hidden
            className={`h-4 w-4 transition-transform motion-reduce:transition-none ${open ? 'rotate-180' : ''}`}
          />
        </span>
      </button>
      {open && (
        <div id={id} className="border-t border-paper-line bg-white px-4 py-4 text-sm sm:px-5">
          {children}
        </div>
      )}
    </div>
  );
}

export function Callout({
  kind = 'note',
  title,
  children,
}: {
  kind?: 'note' | 'example' | 'caution';
  title?: string;
  children: ReactNode;
}) {
  const styles = {
    note: 'border-accent/40 border-l-accent bg-accent-soft/65',
    example: 'border-warn/40 border-l-warn bg-warn-soft/50',
    caution: 'border-signal/45 border-l-signal bg-signal-soft/70',
  }[kind];
  const iconTone = {
    note: 'bg-accent text-white',
    example: 'bg-warn text-white',
    caution: 'bg-signal text-white',
  }[kind];
  const Icon = { note: Info, example: Lightbulb, caution: AlertTriangle }[kind];
  return (
    <aside className={`my-5 rounded-xl border border-l-[5px] px-5 py-4 shadow-card ${styles}`}>
      {title && (
        <p className="mb-2 flex items-center gap-2.5 font-serif text-base font-semibold text-ink">
          <span className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${iconTone}`}>
            <Icon aria-hidden className="h-3.5 w-3.5" />
          </span>
          <span>{title}</span>
        </p>
      )}
      <div className="text-[0.94rem] leading-relaxed text-ink-soft">{children}</div>
    </aside>
  );
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'accent' | 'warn' | 'ok' }) {
  const t = {
    neutral: 'bg-paper-well text-ink-soft border-paper-strong/60',
    accent: 'bg-accent-soft text-accent-dark border-accent/30',
    warn: 'bg-signal-soft text-signal-dark border-signal/35',
    ok: 'bg-ok-soft text-ok border-ok/30',
  }[tone];
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[0.72rem] font-medium leading-tight ${t}`}>{children}</span>;
}

export interface Column {
  key: string;
  label: string;
  align?: 'left' | 'right';
  format?: (v: Cell, row: Row) => ReactNode;
}

export function DataTable({
  rows,
  columns,
  caption,
  maxHeight,
  footnote,
}: {
  rows: Row[];
  columns: Column[];
  caption?: ReactNode;
  maxHeight?: number;
  footnote?: ReactNode;
}) {
  const frameName = useContext(TableNameContext);
  const name = caption ?? frameName;
  return (
    <div>
      <div className="overflow-x-auto rounded-xl border border-ink/15 bg-white shadow-sm" style={maxHeight ? { maxHeight, overflowY: 'auto' } : undefined}>
        <table className="w-full border-collapse text-sm">
          {name && <caption className="sr-only">{name}</caption>}
          <thead className="sticky top-0 z-10 bg-obsidian text-white">
            <tr>
              {columns.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className={`whitespace-nowrap px-4 py-3 font-mono text-[0.72rem] font-semibold uppercase tracking-wider text-white/90 ${c.align === 'right' ? 'text-right' : 'text-left'}`}
                >
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-paper-line">
            {rows.map((r, i) => (
              <tr key={i} className="transition-colors odd:bg-white even:bg-paper/65 hover:bg-accent-soft/45">
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={`px-4 py-2.5 align-top text-ink ${c.align === 'right' ? 'text-right font-medium tabular-nums' : ''}`}
                  >
                    {c.format ? c.format(r[c.key], r) : r[c.key] ?? '–'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {footnote && <p className="mt-2.5 text-xs leading-relaxed text-ink-faint">{footnote}</p>}
    </div>
  );
}

export function downloadText(filename: string, text: string, type = 'text/csv') {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function DownloadRowsButton({ rows, filename }: { rows: Row[]; filename: string }) {
  return (
    <button type="button" className="btn-secondary" onClick={() => downloadText(filename, toCsv(rows))}>
      Download CSV
    </button>
  );
}

export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-full border border-ink/15 bg-paper-well p-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded-full px-3.5 py-1 text-xs font-semibold tracking-tight transition-colors duration-75 motion-reduce:transition-none sm:text-sm ${
            value === o.value
              ? 'bg-obsidian text-white shadow-sm'
              : 'text-ink-soft hover:bg-white hover:text-ink'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2.5 py-6 text-sm text-ink-faint">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-signal border-t-transparent motion-reduce:animate-none" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="rounded-xl border border-signal/40 border-l-4 border-l-signal bg-signal-soft px-4 py-3 text-sm font-medium text-signal-dark shadow-sm">
      {children}
    </div>
  );
}
