import { AlertTriangle, FlaskConical, RefreshCw, ShieldCheck } from 'lucide-react';
import type { Health } from './api';

/** With a dataset open the header shrinks to one line, so the workspace starts near the top of the screen. */
export function EDAgentHeader({ health, compact = false }: { health?: Health | null; compact?: boolean }) {
  if (compact) {
    return (
      <header className="bg-survey-grid border-b border-obsidian-border text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-baseline gap-x-3 px-4 py-2.5 lg:px-8">
          <h1 className="font-serif text-xl font-semibold tracking-tight">EDAgent</h1>
          <p className="text-xs text-white/65">Analysis of your chosen dataset, separate from the crash research.</p>
        </div>
      </header>
    );
  }
  return (
    <header className="bg-survey-grid border-b border-obsidian-border text-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-start justify-between gap-4 px-4 py-9 lg:px-8">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-teal-400/40 bg-teal-400/15 px-3 py-0.5 font-mono text-[0.7rem] font-semibold uppercase tracking-[0.14em] text-teal-200">
              <ShieldCheck aria-hidden className="h-3.5 w-3.5" /> Additional tool · Isolated data workbench
            </span>
          </div>
          <h1 className="mt-2 font-serif text-3xl font-semibold tracking-tight text-white sm:text-5xl">EDAgent</h1>
          <p className="mt-2 max-w-3xl text-white/75">
            A general-purpose exploratory-analysis assistant for <em>your own</em> dataset or a small public one: review its structure and quality,
            build charts, optionally ask grounded questions, and export a report. It does not use or change the Allegheny County crash results
            shown elsewhere on this site.
          </p>
        </div>

        {health && (
          <div className="flex flex-col items-start gap-1 rounded-xl border border-obsidian-border bg-obsidian-surface px-4 py-3 text-xs sm:items-end">
            <span className="flex items-center gap-2 font-semibold text-teal-300">
              <span className="h-2 w-2 rounded-full bg-teal-400" aria-hidden />
              API connected
            </span>
            <span className="font-mono text-[0.7rem] text-white/65">
              AI planning: {health.ai.verified_providers?.length ? 'Model verified' : health.ai.server_configured ? 'Key configured' : health.ai.byok_allowed ? 'BYOK enabled' : 'Optional'}
              {health.ai.providers.some((p) => p.id === health.ai.default_provider && p.server_configured) ? ` · ${health.ai.default_provider === 'groq' ? 'Groq' : health.ai.default_provider} default` : ''}
            </span>
          </div>
        )}
      </div>
    </header>
  );
}

export function EDAgentLoadingPanel({
  statusLabel = 'Initializing workspace',
}: {
  statusLabel?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="relative overflow-hidden rounded-2xl border border-obsidian-border bg-obsidian px-6 py-12 text-center text-white shadow-elevated sm:px-10 sm:py-16"
    >
      <div className="mx-auto max-w-lg">
        <div className="relative mx-auto flex h-16 w-16 items-center justify-center">
          <span
            aria-hidden
            className="absolute inset-0 animate-spin rounded-full border-2 border-obsidian-border border-r-teal-400/50 border-t-teal-400 motion-reduce:animate-none"
          />
          <span className="flex h-12 w-12 items-center justify-center rounded-xl border border-obsidian-border bg-obsidian-surface text-teal-300 shadow-card">
            <FlaskConical aria-hidden className="h-5 w-5" />
          </span>
        </div>

        <div className="mt-5 inline-flex items-center gap-2 rounded-full border border-teal-400/30 bg-teal-400/10 px-3 py-1 font-mono text-[0.68rem] font-semibold uppercase tracking-[0.14em] text-teal-200">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-teal-400 motion-reduce:animate-none" aria-hidden />
          {statusLabel}
        </div>

        <h2 className="mt-4 font-serif text-2xl font-semibold tracking-tight text-white sm:text-3xl">
          Getting EDAgent ready...
        </h2>
        <p className="mt-2.5 text-sm leading-relaxed text-white/75 sm:text-base">
          Please wait a moment while we initialize the workspace. This may take a little time.
        </p>

        <div
          aria-hidden
          className="mx-auto mt-6 h-1.5 w-48 overflow-hidden rounded-full border border-obsidian-border bg-obsidian-surface"
        >
          <div className="edagent-progress-bar h-full rounded-full bg-gradient-to-r from-teal-400/30 via-teal-300 to-teal-400/30 motion-reduce:w-full motion-reduce:animate-none" />
        </div>

        <p className="mt-6 text-xs text-white/50">
          All research chapters, figures, the PDF report and downloads remain ready to browse.
        </p>
      </div>
    </div>
  );
}

export function EDAgentErrorPanel({
  message,
  errorCode,
  onRetry,
}: {
  message: string;
  errorCode?: string | null;
  onRetry: () => void;
}) {
  const isTimeout = errorCode === 'timeout';
  return (
    <div
      role="alert"
      className="rounded-2xl border border-signal/45 bg-obsidian px-6 py-10 text-center text-white shadow-elevated sm:px-10 sm:py-12"
    >
      <div className="mx-auto max-w-lg">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-xl border border-signal/40 bg-signal/15 text-red-300">
          <AlertTriangle aria-hidden className="h-6 w-6" />
        </div>

        <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-signal/40 bg-signal/15 px-3 py-0.5 font-mono text-[0.68rem] font-semibold uppercase tracking-[0.14em] text-red-200">
          {isTimeout ? 'Connection timed out' : 'Backend unavailable'}
        </div>

        <h2 className="mt-3.5 font-serif text-2xl font-semibold tracking-tight text-white sm:text-3xl">
          {isTimeout ? 'EDAgent took too long to respond' : 'Could not connect to EDAgent'}
        </h2>
        <p className="mt-2.5 text-sm leading-relaxed text-white/80">
          {message} The EDAgent server may still be waking up (free hosting can take about a minute to start) or may be temporarily unreachable.
        </p>

        <div className="mt-6 flex justify-center">
          <button type="button" className="btn-primary px-6" onClick={onRetry}>
            <RefreshCw aria-hidden className="h-4 w-4" /> Retry
          </button>
        </div>

        <p className="mt-5 text-xs text-white/55">
          The research chapters, figures, report reader and resources do not depend on this server.
        </p>
      </div>
    </div>
  );
}

export function EDAgentLoadingScreen() {
  return (
    <div>
      <EDAgentHeader />
      <div className="mx-auto max-w-7xl px-4 py-8 lg:px-8">
        <EDAgentLoadingPanel />
      </div>
    </div>
  );
}
