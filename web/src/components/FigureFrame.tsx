import { ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import { Badge, TableNameContext } from './ui';

/** Shared caption, view status and reset for figures and tables. */
export function FigureFrame({
  kind = 'Figure',
  label,
  caption,
  exploring = false,
  onReset,
  children,
}: {
  kind?: 'Figure' | 'Table';
  label: string;
  caption: ReactNode;
  exploring?: boolean;
  onReset?: () => void;
  children: ReactNode;
}) {
  const anchor = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
  const captionId = `${anchor}-caption`;
  return (
    <figure
      id={anchor}
      aria-labelledby={captionId}
      className="my-8 scroll-mt-28 overflow-hidden rounded-lg border border-paper-line bg-paper-card shadow-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-paper-line px-4 py-3 sm:px-5">
        <figcaption id={captionId} className="max-w-3xl text-[0.95rem] leading-snug text-ink">
          <span className="font-semibold">{label}.</span> {caption}
        </figcaption>
        <div className="flex shrink-0 flex-wrap items-center gap-2" aria-live="polite">
          {exploring ? (
            <>
              <Badge tone="warn">Exploring — differs from published view</Badge>
              {onReset && (
                <button type="button" onClick={onReset} className="btn-secondary">
                  <RotateCcw aria-hidden className="h-3.5 w-3.5" /> Report view
                </button>
              )}
            </>
          ) : (
            <Badge tone="accent">{kind === 'Table' ? 'As published' : 'Published report view'}</Badge>
          )}
        </div>
      </div>
      <div className="px-2 py-3 sm:px-4">
        <TableNameContext.Provider value={typeof caption === 'string' ? `${label}: ${caption}` : label}>{children}</TableNameContext.Provider>
      </div>
    </figure>
  );
}
