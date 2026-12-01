import { ReactNode, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Lightbulb, BookOpen, ArrowLeft, ArrowRight } from 'lucide-react';
import { Disclosure } from '../components/ui';

export interface TocEntry {
  id: string;
  number: string;
  title: string;
}

export function sectionAnchor(number: string) {
  return `sec-${number.replace(/\./g, '-')}`;
}

/** A numbered report section. */
export function S({ number, title, children }: { number: string; title: string; children: ReactNode }) {
  return (
    <section id={sectionAnchor(number)} className="scroll-mt-32 border-t-2 border-ink/10 pt-9 first:border-t-0 first:pt-2">
      <div className="flex flex-wrap items-baseline gap-3">
        <span className="font-stat text-3xl font-bold leading-none text-signal tabular-nums">{number}</span>
        <h2 className="font-serif text-2xl font-semibold tracking-tight text-ink sm:text-[1.65rem]">{title}</h2>
      </div>
      <div className="report-prose mt-4">{children}</div>
    </section>
  );
}

/** Sub-heading inside a section (appendix sub-parts). */
export function H({ children }: { children: ReactNode }) {
  return <h3 className="mt-8 border-b border-paper-line pb-1.5 font-serif text-lg font-semibold text-ink">{children}</h3>;
}

/** The report's “in practice” illustrative paragraphs, collapsed by default for readability. */
export function Example({ title = 'Practical example', children }: { title?: string; children: ReactNode }) {
  return (
    <Disclosure
      className="my-6 border-ink/15 border-l-[5px] border-l-warn bg-white"
      summary={
        <span className="flex flex-wrap items-center gap-2.5 text-ink">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-warn text-white">
            <Lightbulb aria-hidden className="h-3.5 w-3.5" />
          </span>
          <span>{title}</span>
          <span className="rounded-full bg-warn-soft px-2 py-0.5 font-mono text-[0.65rem] font-semibold uppercase tracking-wider text-warn">
            Field case
          </span>
        </span>
      }
    >
      <div className="report-prose">{children}</div>
    </Disclosure>
  );
}

function useActiveSection(ids: string[]) {
  const [active, setActive] = useState(ids[0]);
  useEffect(() => {
    const obs = new IntersectionObserver(
      (entries) => {
        const vis = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (vis[0]) setActive(vis[0].target.id);
      },
      { rootMargin: '-110px 0px -65% 0px' },
    );
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (el) obs.observe(el);
    });
    return () => obs.disconnect();
  }, [ids]);
  return active;
}

function useReadProgress() {
  const [pct, setPct] = useState(0);
  useEffect(() => {
    const update = () => {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      setPct(h > 0 ? Math.min(100, Math.max(0, (window.scrollY / h) * 100)) : 0);
    };
    update();
    window.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update, { passive: true });
    return () => {
      window.removeEventListener('scroll', update);
      window.removeEventListener('resize', update);
    };
  }, []);
  return pct;
}

export function ChapterLayout({
  eyebrow,
  title,
  lead,
  toc,
  pages,
  prev,
  next,
  children,
}: {
  eyebrow: string;
  title: string;
  lead?: ReactNode;
  toc: TocEntry[];
  pages: string;
  prev?: { to: string; label: string };
  next?: { to: string; label: string };
  children: ReactNode;
}) {
  const active = useActiveSection(toc.map((t) => t.id));
  const progress = useReadProgress();
  const startPage = Number(pages.match(/^\d+/)?.[0]) || 1;

  return (
    <div>
      <div aria-hidden className="pointer-events-none fixed inset-x-0 top-0 z-50 h-[3px] bg-transparent">
        <div className="h-full bg-signal transition-[width] duration-150 motion-reduce:transition-none" style={{ width: `${progress}%` }} />
      </div>

      {/* FULL-WIDTH DARK EDITORIAL CHAPTER BANNER */}
      <header className="bg-survey-grid border-b border-obsidian-border text-white">
        <div className="mx-auto max-w-7xl px-4 py-9 lg:px-8 lg:py-12">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="inline-flex items-center gap-2 rounded-full border border-signal/50 bg-signal/15 px-3 py-0.5 font-mono text-[0.72rem] font-semibold uppercase tracking-[0.14em] text-red-200">
              {eyebrow}
            </span>
            <Link
              to={`/report?page=${startPage}`}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-white/10 px-3.5 py-1 font-mono text-xs text-white/90 transition-colors hover:border-white hover:bg-white hover:text-obsidian"
            >
              <BookOpen aria-hidden className="h-3.5 w-3.5 text-signal" />
              Report pp. {pages}
            </Link>
          </div>
          <h1 className="mt-3 font-serif text-3xl font-semibold tracking-tight text-white sm:text-5xl">{title}</h1>
          {lead && <div className="mt-3 max-w-3xl text-lg leading-relaxed text-white/75">{lead}</div>}

          <details className="mt-5 rounded-xl border border-white/15 bg-obsidian-surface px-4 py-3 lg:hidden">
            <summary className="cursor-pointer font-mono text-xs font-semibold uppercase tracking-wider text-teal-300">
              Sections in this chapter
            </summary>
            <ul className="mt-3 space-y-1.5 border-t border-white/10 pt-3 text-sm">
              {toc.map((t) => (
                <li key={t.id}>
                  <a className="text-white/85 underline decoration-white/25 underline-offset-2 hover:text-white" href={`#${t.id}`}>
                    <span className="mr-2 font-mono text-xs text-signal">{t.number}</span>
                    {t.title}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        </div>
      </header>

      <div className="mx-auto grid max-w-7xl gap-8 px-4 py-8 lg:grid-cols-[17rem_minmax(0,1fr)] lg:gap-12 lg:px-8 lg:py-12">
        <nav aria-label="Sections in this chapter" className="hidden lg:block">
          <div className="sticky top-32 space-y-4">
            <div className="rounded-xl border border-ink/15 bg-paper-card p-5 shadow-card">
              <p className="mb-3 font-mono text-[0.68rem] font-semibold uppercase tracking-[0.15em] text-ink-faint">
                On this page
              </p>
              <ul className="space-y-1 border-l-2 border-paper-line text-sm">
                {toc.map((t) => {
                  const isCurrent = active === t.id;
                  return (
                    <li key={t.id} className="-ml-[2px]">
                      <a
                        href={`#${t.id}`}
                        aria-current={isCurrent ? 'location' : undefined}
                        className={`flex items-baseline gap-2.5 border-l-2 py-1.5 pl-3 pr-2 leading-snug transition-colors ${
                          isCurrent
                            ? 'border-signal bg-signal-soft/75 font-semibold text-ink'
                            : 'border-transparent text-ink-soft hover:border-ink/30 hover:text-ink'
                        }`}
                      >
                        <span className={`shrink-0 font-mono text-xs ${isCurrent ? 'text-signal' : 'text-ink-faint'}`}>{t.number}</span>
                        <span>{t.title}</span>
                      </a>
                    </li>
                  );
                })}
              </ul>
              <div className="mt-5 border-t border-paper-line pt-4">
                <p className="font-mono text-[0.7rem] text-ink-faint">Source PDF pages {pages}</p>
                <Link className="mt-1.5 inline-flex items-center gap-1.5 text-xs font-semibold text-accent-dark hover:text-signal" to={`/report?page=${startPage}`}>
                  <BookOpen aria-hidden className="h-3.5 w-3.5" /> Open in PDF reader →
                </Link>
              </div>
            </div>
          </div>
        </nav>

        <article className="min-w-0">
          <div className="space-y-4">{children}</div>

          <footer className="mt-14 grid gap-4 border-t-2 border-ink pt-7 text-sm sm:grid-cols-2">
            {prev ? (
              <Link
                className="card group flex items-center justify-between gap-3 p-5 transition-all hover:-translate-y-0.5 hover:border-ink hover:shadow-plate motion-reduce:transition-none"
                to={prev.to}
              >
                <span className="flex items-center gap-3">
                  <ArrowLeft aria-hidden className="h-4 w-4 text-ink-faint transition-transform group-hover:-translate-x-1 group-hover:text-signal" />
                  <span>
                    <span className="block font-mono text-[0.68rem] uppercase tracking-wider text-ink-faint">Previous chapter</span>
                    <span className="font-serif text-base font-semibold text-ink group-hover:text-signal-dark">{prev.label}</span>
                  </span>
                </span>
              </Link>
            ) : (
              <span className="hidden sm:block" />
            )}
            {next && (
              <Link
                className="card group flex items-center justify-end gap-3 bg-obsidian p-5 text-right text-white transition-all hover:-translate-y-0.5 hover:bg-obsidian-surface hover:shadow-elevated motion-reduce:transition-none"
                to={next.to}
              >
                <span>
                  <span className="block font-mono text-[0.68rem] uppercase tracking-wider text-signal">Next chapter</span>
                  <span className="font-serif text-base font-semibold text-white">{next.label}</span>
                </span>
                <ArrowRight aria-hidden className="h-4 w-4 text-signal transition-transform group-hover:translate-x-1" />
              </Link>
            )}
          </footer>
        </article>
      </div>
    </div>
  );
}

export function toc(entries: [string, string][]): TocEntry[] {
  return entries.map(([number, title]) => ({ id: sectionAnchor(number), number, title }));
}
