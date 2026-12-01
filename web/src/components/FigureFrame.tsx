import { ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import { Badge, TableNameContext } from './ui';

/**
 * Shared frame for every report figure and table: exact report caption, a badge
 * showing whether the reader sees the published view or an exploration (with reset),
 * optional controls and short notes.
 */
export function FigureFrame({
  kind = 'Figure',
  label,
  caption,
  exploring = false,
  onReset,
  controls,
  children,
  notes,
}: {
  kind?: 'Figure' | 'Table';
  label: string;
  caption: ReactNode;
  exploring?: boolean;
  onReset?: () => void;
  controls?: ReactNode;
  children: ReactNode;
  notes?: ReactNode;
}) {
  const anchor = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
  const captionId = `${anchor}-caption`;
  return (
    <figure
      id={anchor}
      aria-labelledby={captionId}
      className="my-9 scroll-mt-32 overflow-hidden rounded-xl border border-ink/20 border-t-[3px] border-t-ink bg-paper-card shadow-card"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2.5 border-b border-paper-line bg-paper/70 px-4 py-4 sm:px-6">
        <figcaption id={captionId} className="max-w-3xl text-[0.97rem] leading-snug text-ink">
          <span className="mr-2 inline-block rounded bg-obsidian px-2 py-0.5 font-mono text-xs font-semibold uppercase tracking-wider text-white">
            {label}
          </span>
          <span className="font-medium">{caption}</span>
        </figcaption>
        <div className="flex shrink-0 flex-wrap items-center gap-2" aria-live="polite">
          {exploring ? (
            <>
              <Badge tone="warn">Exploring — differs from published view</Badge>
              {onReset && (
                <button type="button" onClick={onReset} className="btn-secondary py-1 text-xs">
                  <RotateCcw aria-hidden className="h-3.5 w-3.5" /> Report view
                </button>
              )}
            </>
          ) : (
            <Badge tone="accent">{kind === 'Table' ? 'As published' : 'Published report view'}</Badge>
          )}
        </div>
      </div>
      {controls && (
        <div className="flex flex-wrap items-center gap-3 border-b border-paper-line bg-paper-well/50 px-4 py-2.5 sm:px-6">
          {controls}
        </div>
      )}
      <div className="px-2.5 py-5 sm:px-6">
        <TableNameContext.Provider value={typeof caption === 'string' ? `${label}: ${caption}` : label}>
          {children}
        </TableNameContext.Provider>
      </div>
      {notes && (
        <div className="border-t border-paper-line bg-paper/55 px-4 py-3.5 text-sm leading-relaxed text-ink-soft sm:px-6">
          {notes}
        </div>
      )}
    </figure>
  );
}
